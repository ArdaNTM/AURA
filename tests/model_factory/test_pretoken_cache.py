from argparse import Namespace
import hashlib
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts" / "model_factory"))
import dataset_manifest as gate
import pretoken_cache as cache
import prepare_dataset as prep
import train_local


class PretokenCache(unittest.TestCase):
    def test_hash_identity_and_private_no_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "tokens.json"
            identity = {"context": 192}
            row = ["train", "digest", [1, 2], [-100, 2]]
            sha = cache.write(p, identity, [row])
            self.assertEqual(list(cache.records(p, sha, identity)), [row])
            with self.assertRaises(gate.ValidationError):
                list(cache.records(p, sha, {"context": 256}))
            with self.assertRaises(FileExistsError):
                cache.write(p, identity, [])
            p.chmod(0o644)
            with self.assertRaises(gate.ValidationError):
                list(cache.records(p, sha, identity))

    def test_training_data_path_reuses_tokens_but_rechecks_parquet(self):
        try:
            import pyarrow as pa
            import pyarrow.parquet as pq
            from tokenizers import Tokenizer, models, pre_tokenizers
            from transformers import PreTrainedTokenizerFast
        except ImportError:
            self.skipTest("PyArrow and local tokenizer required")
        p = train_local
        vocab = ["[UNK]", p.col.PAD_TOKEN, p.tok.START, p.tok.END, "user", "assistant", "Merhaba", "Ankara"]
        backend = Tokenizer(models.WordLevel({v: i for i,v in enumerate(vocab)},unk_token="[UNK]"))
        backend.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
        tok = PreTrainedTokenizerFast(tokenizer_object=backend, pad_token=p.col.PAD_TOKEN, eos_token=p.tok.END,
            unk_token="[UNK]", additional_special_tokens=[p.tok.START],
            chat_template="{% for message in messages %}{{ '<|im_start|>' + message.role + '\n' + message.content + '<|im_end|>\n' }}{% endfor %}")
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp); source=base/"train.parquet"; artifact=base/"cache.json"
            rows=[]
            for i,split in enumerate(("train","validation","test")):
                m=[{"role":"user","content":"Merhaba "+("Ankara "*(i+1)).strip()},
                   {"role":"assistant","content":"Ankara"}]
                rows.append(dict(id=f"sample-{i}",group_id=f"group-{i}",source_id="synthetic",split=split,
                    approved=True,privacy_reviewed=True,license="MIT",lang="tr",
                    content_sha256=prep.content_digest(m),messages=m))
            pq.write_table(pa.Table.from_pylist(rows,schema=prep.schema_for(pa)),source,compression="zstd")
            args=Namespace(dataset=source,dataset_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                           allow_license=["MIT"],max_length=192,revision=p.PRODUCTION_REVISION)
            expected=p.prepare_rows(args,tok,pa,pq)
            receipt=p.prepare_rows(args,tok,pa,pq,create_cache=artifact)
            args.pretoken_cache=artifact;args.pretoken_cache_sha256=receipt["sha256"]
            with patch.object(p,"encode_chat",side_effect=AssertionError("cache called tokenizer")):
                self.assertEqual(p.prepare_rows(args,tok,pa,pq),expected)
            source.write_bytes(source.read_bytes()+b"changed")
            with self.assertRaises(gate.ValidationError):
                p.prepare_rows(args,tok,pa,pq)
