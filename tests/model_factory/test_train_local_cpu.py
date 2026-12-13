"""Optional actual TRL/PEFT subprocess-free smoke: no weights, no data download."""

from argparse import Namespace
import os
from pathlib import Path
import tempfile
import unittest


@unittest.skipUnless(os.environ.get("AURA_RUN_TINY_CPU_LORA_TEST") == "1",
                     "Opt-in real TRL smoke requires Model Factory dependencies")
class TinyCpuLora(unittest.TestCase):
    def test_partial_resume_equals_uninterrupted_and_final_adapter_reexports(self):
        import sys
        import torch
        from datasets import Dataset
        from peft import get_peft_model, LoraConfig
        from safetensors.torch import load_file
        from tokenizers import Tokenizer, models, pre_tokenizers
        from transformers import (PreTrainedTokenizerFast, Qwen3Config, Qwen3ForCausalLM,
                                  TrainerCallback, set_seed)
        from trl import SFTConfig, SFTTrainer

        scripts = Path(__file__).resolve().parents[2] / "scripts" / "model_factory"
        sys.path.insert(0, str(scripts))
        try:
            import train_local as prod
        finally:
            sys.path.remove(str(scripts))
        vocab = ["[UNK]", prod.col.PAD_TOKEN, prod.tok.START, prod.tok.END, "user", "assistant",
                 "Merhaba", "AURA", "Selam", "Ankara", "Günaydın"]
        base_tokenizer = Tokenizer(models.WordLevel({s: i for i, s in enumerate(vocab)}, unk_token="[UNK]"))
        base_tokenizer.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
        tok = PreTrainedTokenizerFast(tokenizer_object=base_tokenizer, pad_token=prod.col.PAD_TOKEN,
            eos_token=prod.tok.END, unk_token="[UNK]", additional_special_tokens=[prod.tok.START],
            model_max_length=128, chat_template="{% for message in messages %}"
            "{{ '<|im_start|>' + message.role + '\\n' + message.content + '<|im_end|>\\n' }}{% endfor %}")
        records = []
        pairs = (("Merhaba AURA", "Selam AURA"), ("Selam AURA", "Günaydın Ankara"),
                 ("Günaydın Ankara", "Merhaba AURA"), ("Merhaba Ankara", "Günaydın AURA"))
        for prompt, answer in pairs:
            ids, labels = prod.encode_chat(tok, [
                {"role": "user", "content": prompt}, {"role": "assistant", "content": answer}], 128)
            self.assertEqual(labels.count(tok.eos_token_id), 1)
            records.append({"input_ids": ids, "labels": labels})
        fixture = Dataset.from_list(records)
        params = Namespace(max_length=128, steps=2, save_steps=1, accumulate=1, seed=42)

        class StopAfterSave(TrainerCallback):
            def on_save(self, args, state, control, **kwargs):
                if state.global_step == 1:
                    control.should_training_stop = True
                return control

        def base_model():
            set_seed(42)
            return Qwen3ForCausalLM(Qwen3Config(vocab_size=len(tok), hidden_size=32,
                intermediate_size=64, num_hidden_layers=1, num_attention_heads=4,
                num_key_value_heads=2, head_dim=8, max_position_embeddings=128,
                pad_token_id=tok.pad_token_id, eos_token_id=tok.eos_token_id, use_cache=False))

        def trainer_at(directory, *, interrupt=False):
            model = get_peft_model(base_model(), LoraConfig(r=8, lora_alpha=16, lora_dropout=0.05,
                target_modules=["q_proj", "k_proj", "v_proj", "o_proj"], task_type="CAUSAL_LM", bias="none"))
            options = prod.trainer_options(params, directory, bf16=False)
            options.update(use_cpu=True, fp16=False, optim="adamw_torch", disable_tqdm=True,
                           logging_strategy="no")
            callbacks = [prod.checkpoint_callback(TrainerCallback)]
            if interrupt:
                callbacks.append(StopAfterSave())
            return SFTTrainer(model=model, processing_class=tok,
                data_collator=prod.make_collator(torch, tok, params.max_length),
                args=SFTConfig(**options), train_dataset=fixture, eval_dataset=fixture, callbacks=callbacks)

        threads = torch.get_num_threads()
        torch.set_num_threads(1)
        try:
            with tempfile.TemporaryDirectory() as work:
                root = Path(work)
                interrupted = trainer_at(root / "interrupted", interrupt=True)
                interrupted.train()
                self.assertEqual(interrupted.state.global_step, 1)
                first = root / "interrupted" / "checkpoint-1"
                prod.verify_checkpoint(first, 1)
                resumed = trainer_at(root / "interrupted")
                resumed.train(resume_from_checkpoint=str(first))
                self.assertEqual(resumed.state.global_step, 2)
                final = root / "interrupted" / "checkpoint-2"
                prod.verify_checkpoint(final, 2)

                uninterrupted = trainer_at(root / "uninterrupted")
                uninterrupted.train()
                self.assertEqual(uninterrupted.state.global_step, 2)
                target = load_file(root / "uninterrupted" / "checkpoint-2" / "adapter_model.safetensors")
                recovered = prod.recover_final_adapter(base_model(), final)
                recovered.save_pretrained(root / "reexported", safe_serialization=True)
                for path in (final, root / "reexported"):
                    actual = load_file(path / "adapter_model.safetensors")
                    self.assertEqual(actual.keys(), target.keys())
                    self.assertTrue(all(torch.equal(tensor, actual[key]) for key, tensor in target.items()))
                self.assertFalse((final.parent / "checkpoint-3").exists())
        finally:
            torch.set_num_threads(threads)
