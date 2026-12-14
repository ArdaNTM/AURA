"""Generate the original synthetic 192/320 GPU-only throughput diagnostic."""
import argparse
import hashlib
from pathlib import Path
import tempfile

TOKENIZER_HASHES = {
    "tokenizer.json": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
    "tokenizer_config.json": "a62ff0a2472a0fa1b8eaabcb57c59b58afa42a22831dc141400b6e0cf2b65ce3",
}
TOPICS=("afiş","saat","çorap","raf","seramik","bitki","kumaş","kitap",
        "fener","kavanoz","tabak","kalem","vazo","minder","bardak","mandal")
DATA="LicenseRef-AURA-Benchmark-Only"

def generate(tokenizer_dir, output):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from transformers import AutoTokenizer
    from prepare_dataset import content_digest, schema_for
    from train_local import encode_chat
    from verify_dataset import PromptOverlap, verify

    if pa.__version__ != "21.0.0" or output.suffix != ".parquet":
        raise ValueError("Sabit PyArrow 21.0.0 ve yeni .parquet çıktı gerekli.")
    source = tokenizer_dir.resolve(strict=True)
    for name,pin in TOKENIZER_HASHES.items():
        path=source/name
        if not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=pin:
            raise ValueError("Sabit Qwen3 tokenizer SHA-256 eşleşmedi.")
    tok=AutoTokenizer.from_pretrained(source,local_files_only=True,use_fast=True,trust_remote_code=False)
    rows=[]
    for i,topic in enumerate(TOPICS):
        wanted=192 if i%2==0 else 320
        split="train" if i<12 else "validation" if i<14 else "test"
        prefix=f"Kurgusal {topic} atölyesinde uydurma {i} numaralı rafın deneme envanteri listeleniyor:"
        messages=[{"role":"user","content":prefix},
                  {"role":"assistant","content":f"Bu örnek rafta {i+1} {topic} kutusu bulunmaktadır."}]
        delta=wanted-len(encode_chat(tok,messages,512)[0])
        for amount in range(max(0,delta-8),delta+9):
            messages[0]["content"]=prefix+" örnek"*amount
            tokens,labels=encode_chat(tok,messages,512)
            if len(tokens)==wanted:
                break
        if len(tokens)!=wanted or labels[0]!=-100 or labels.count(tok.eos_token_id)!=1 or sum(x!=-100 for x in labels)<2:
            raise ValueError("Tanı satırı hedef boyut veya etiket sözleşmesini karşılamadı.")
        id_=f"a10-mixed512-{i:02}"
        rows.append(dict(id=id_,source_id="a10-synth-mixed512",group_id=id_,split=split,lang="tr",
                      approved=True,privacy_reviewed=True,license=DATA,
                      content_sha256=content_digest(messages),messages=messages))
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage=Path(temp)/"probe.parquet"
        pq.write_table(pa.Table.from_pylist(rows,schema=schema_for(pa)),stage,compression="zstd")
        with stage.open("rb") as stream:
            digest=hashlib.file_digest(stream,"sha256").hexdigest()
        overlap=PromptOverlap()
        counts=verify(stage,digest,{DATA},pa,pq,observe=overlap.observe)
        if counts!={"train":12,"validation":2,"test":2} or overlap.report()["distinct_overlapping_prompts"]:
            raise ValueError("Tanı kümesi veya kümeler arası yalıtım geçersiz.")
        import os
        os.link(stage,output)
    return digest

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("--tokenizer-dir",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    print(generate(a.tokenizer_dir,a.output))
