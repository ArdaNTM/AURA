from argparse import Namespace
from contextlib import ExitStack
import hashlib
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts/model_factory"))
import training_layout as layout
import train_local as train
import steady_metrics as steady
import prepare_dataset as prep
sys.path.pop(0)


class LayoutContract(unittest.TestCase):
    def test_closed_default_and_context_limit(self):
        self.assertIsNone(layout.requested(Namespace(max_length=512)))
        settings = dict(batch_layout=layout.PACK512, training_precision="bf16",
                        training_weights="nf4",training_optimizer="adamw-torch",micro_batch_size=1)
        self.assertEqual(layout.requested(Namespace(max_length=512,**settings))["flash_attn_version"],layout.FA2_PIN)
        for ctx in (192, 2048, 4096):
            with self.assertRaises(train.gate.ValidationError):
                layout.requested(Namespace(max_length=ctx,**settings))

    def test_resume_reproduces_exact_execution(self):
        ex = {"layout":layout.PACK512,"weight_dtype":"bf16","micro_batch_size":1,
              "optimizer":"adamw-torch","flash_attn_version":layout.FA2_PIN,"pack_sha256":"a"*64}
        identity = {"execution":ex,"profile":layout.BF16_LORA,"precision":"bf16","max_length":512}
        self.assertTrue(layout.valid_identity(identity))
        self.assertEqual(layout.resume_options(identity),["--batch-layout","pack512-fa2","--training-precision",
            "bf16","--training-weights","bf16","--micro-batch-size","1","--training-optimizer","adamw-torch"])
        self.assertFalse(layout.valid_identity({**identity,"precision":"fp16"}))
        self.assertFalse(layout.valid_identity({**identity,"execution":{**ex,"micro_batch_size":2}}))
        self.assertFalse(layout.valid_identity({**identity,"execution":{**ex,"pack_sha256":"wrong"}}))

    def test_liger_opt_in_pin_is_bound_to_resume(self):
        args=Namespace(max_length=512,batch_layout="bucketed",training_precision="fp16",
            training_loss_backend="liger-ce",liger_wheel=Path("/fixture.whl"))
        execution=layout.requested(args)
        identity=dict(execution={**execution,"pack_sha256":None},precision="fp16",profile=layout.STOCK)
        self.assertTrue(layout.valid_identity(identity))
        self.assertEqual(layout.resume_options(identity)[-2:],["--training-loss-backend","liger-ce"])
        identity["execution"]["liger_wheel_sha256"]="0"*64
        self.assertFalse(layout.valid_identity(identity))
        args.liger_wheel=None
        with self.assertRaises(train.gate.ValidationError):
            layout.requested(args)

    def test_shifted_sum_uses_accumulation_denominator(self):
        try:
            import torch
        except ImportError:
            self.skipTest("PyTorch CPU optional")
        torch.manual_seed(7)
        logits=torch.randn(1,8,7,requires_grad=True)
        a=torch.tensor([[6,1,-100,2]])  # the non-masked first item is not a predicted target
        b=torch.tensor([[-100,3,2,4]])
        x=layout.token_loss(Namespace(logits=logits[:,:4]),a,5)
        y=layout.token_loss(Namespace(logits=logits[:,4:]),b,5)
        l=torch.cat([logits[0,:3],logits[0,4:7]],0)
        expected=torch.nn.functional.cross_entropy(l,torch.cat([a[0,1:],b[0,1:]]),ignore_index=-100)
        self.assertTrue(torch.allclose(x+y,expected,rtol=0,atol=1e-6))
        self.assertFalse(torch.allclose((layout.token_loss(Namespace(logits=logits[:,:4]),a)+
            layout.token_loss(Namespace(logits=logits[:,4:]),b))/2,expected,rtol=0,atol=1e-6))

    @unittest.skipUnless(sys.platform=="linux","Model Factory training uses a Linux lease")
    def test_actual_train_collator_checkpoint_and_resume_cpu_dependency_control(self):
        try:
            import torch
            import pyarrow as pa
            import pyarrow.parquet as pq
            from tokenizers import Tokenizer,models,pre_tokenizers
            from transformers import AutoTokenizer,PreTrainedTokenizerFast,Qwen3Config,Qwen3ForCausalLM
            import peft,trl,datasets
        except ImportError:
            self.skipTest("Optional pinned Trainer CPU dependencies")
        torch.set_num_threads(1)
        vocab=["[UNK]",train.col.PAD_TOKEN,train.tok.START,train.tok.END,"user","assistant","Merhaba","Ankara"]
        backend=Tokenizer(models.WordLevel({v:i for i,v in enumerate(vocab)},unk_token="[UNK]"))
        backend.pre_tokenizer=pre_tokenizers.WhitespaceSplit()
        tokenizer=PreTrainedTokenizerFast(tokenizer_object=backend,pad_token=train.col.PAD_TOKEN,eos_token=train.tok.END,
            unk_token="[UNK]",additional_special_tokens=[train.tok.START],
            chat_template="{% for message in messages %}{{ '<|im_start|>' + message.role + '\n' + message.content + '<|im_end|>\n' }}{% endfor %}")
        def cpu_model(*_):
            config=Qwen3Config(vocab_size=len(vocab),hidden_size=32,intermediate_size=64,num_hidden_layers=1,
                num_attention_heads=2,num_key_value_heads=1,head_dim=16,max_position_embeddings=512,
                pad_token_id=1,eos_token_id=3,use_cache=False,attn_implementation="sdpa")
            return Qwen3ForCausalLM(config)
        original_opts=train.trainer_options
        def cpu_opts(*a,**kw):
            return {**original_opts(*a,**kw),"fp16":False,"bf16":False,"use_cpu":True}
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root=Path(tmp); base=root/"base"; base.mkdir()
            train.write_json(base/train.SOURCE,train.source(train.PRODUCTION_REVISION))
            path=root/"train.parquet"
            rows=[]
            for n in range(13):
                m=[{"role":"user","content":"Merhaba "+("Ankara "*(160+n*17)).strip()},
                   {"role":"assistant","content":("Ankara "*(1+n%5)).strip()}]
                rows.append(dict(id=f"sample-{n}",group_id=f"topic-{n}",source_id="synthetic",split="train" if n<11 else
                    ("validation" if n==11 else "test"),approved=True,privacy_reviewed=True,license="MIT",lang="tr",
                    content_sha256=prep.content_digest(m),messages=m))
            pq.write_table(pa.Table.from_pylist(rows,schema=prep.schema_for(pa)),path,compression="zstd")
            for obj,name,value in ((AutoTokenizer,"from_pretrained",tokenizer),(train,"base_ready",None),(train,"verify_production_weights",None),
                    (train,"require_cuda",True),(layout,"runtime_check",None),(layout,"check_headroom",None)):
                stack.enter_context(patch.object(obj,name,return_value=value))
            class FixtureEvent:
                def record(self): pass
                def query(self): return True
                def elapsed_time(self, end): return 50.
            stack.enter_context(patch.object(train,"cuda_meter",side_effect=lambda _:steady.SteadySteps(FixtureEvent)))
            stack.enter_context(patch.object(train,"experimental_base",side_effect=cpu_model))
            stack.enter_context(patch.object(train,"trainer_options",side_effect=cpu_opts))
            common=dict(base=base,dataset=path,dataset_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                revision=train.PRODUCTION_REVISION,allow_license=["MIT"],max_length=512,steps=3,
                save_steps=1,accumulate=2,seed=42,batch_layout=layout.PACK512,training_precision="bf16",
                training_weights="nf4",training_optimizer="adamw-torch",micro_batch_size=1,
                resume_step=None,pause_after_checkpoint=None)
            p0=root/"base-run"; p1=root/"resumed-run"
            cache_path=root/"cache"/"data.json"; cache_path.parent.mkdir(mode=0o700)
            import json
            cached=train.prepare_rows(Namespace(**common),tokenizer,pa,pq,create_cache=cache_path)
            baseline=train.train(Namespace(**common,run_dir=p0,pretoken_cache=cache_path,pretoken_cache_sha256=cached["sha256"]))
            part=train.train(Namespace(**{**common,"pause_after_checkpoint":2},run_dir=p1))
            self.assertEqual(part["status"],"checkpoint_paused")
            receipt=p1/train.RUN
            pin=train.plan_resume(Namespace(run_dir=p1,resume_step=2,revision=common["revision"],
                dataset_sha256=common["dataset_sha256"],run_identity_sha256=hashlib.sha256(receipt.read_bytes()).hexdigest()))
            self.assertIn("pack512-fa2",pin["train_arguments"])
            resumed=train.train(Namespace(**{**common,"resume_step":2},run_dir=p1,checkpoint_sha256=pin["checkpoint_sha256"]))
            self.assertEqual(baseline["steps"],resumed["steps"])
            measured = json.loads((p0/"experiment-step-3.json").read_text())["steady_state"]
            self.assertEqual((measured["measured_optimizer_steps"], measured["warmup_optimizer_steps"]), (1,2))
            self.assertEqual(measured["non_padding_tokens_per_second"], measured["non_padding_tokens"] / 0.05)
            resumed_measure = json.loads((p1/"experiment-step-3.json").read_text())["steady_state"]
            self.assertIsNone(resumed_measure["non_padding_tokens_per_second"])
            for rel in ("adapter/adapter_model.safetensors","checkpoints/checkpoint-3/adapter_model.safetensors"):
                self.assertEqual((p0/rel).read_bytes(),(p1/rel).read_bytes(),rel)
            self.assertEqual(json.loads((p0/train.RUN).read_text()),json.loads(receipt.read_text()))

if __name__=="__main__":
    unittest.main()
