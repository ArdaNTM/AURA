# Model Factory: yerel LoRA → BF16 → GGUF → Ollama

Bu adımlar yalnızca sahibi tarafından ayrılmış Model Factory Linux/WSL2
ortamında çalıştırılır. Kaynak arşivini, çalışma dizinlerini, Python ortamını,
llama.cpp ağacını ve tüm ara dosyaları D: üzerindeki ayrı VHDX'e yerleştir;
aktarma çıktısı için aynı hazırlanan kök altındaki çıktı dizinini kullan.
AURA Core'un ortamı, Windows, WSL yapılandırması veya Oracle kurulumu
değiştirilmez. Önce kapalı ve boş alanı yeterli olan veri alanını doğrula;
merge sırasında BF16 temel ve çıktı aynı anda bulunur, nicemlemede BF16 GGUF,
önem matrisi ve iki nicemleme de eş zamanlı disk kullanır. Bunlar CPU adımlarıdır,
CUDA eğitim ortamı ve RAM/VRAM kabulü ayrıdır. Süre ve tepe bellek 4B ile ölçülmedi.

## 1. Sabit llama.cpp kaynak kodundan derle

Ayrı Python 3.12 Model Factory ortamı, Git, C++ derleyicisi ve CMake gereklidir.
Kurulum komutu git ile yalnızca herkese açık **kaynak kodunu indirir**.
Yalnız sabit 40 haneli commit indirilir ve checkout öncesinde doğrulanır.
Başarılı kaynak ağacı özel bir dizine, mevcut dosyaların üzerine yazmadan
yayımlanır. Kesilen indirmeyi aynı hedefle yeniden başlatabilirsin.
Derleme için boş yeni bir dizin seç; kaynak ağacına derleme yapma.

```bash
bash "$ACT" gguf fetch-source --output "$AURA_MF_ROOT/llama-b7580"
bash "$ACT" gguf build \
  --llama-src "$AURA_MF_ROOT/llama-b7580" --build-dir "$AURA_MF_ROOT/llama-build" --jobs 2
```

Dönüştürücü, depodaki sabit `gguf-py` kodunu kullanır. Merge ve dönüştürme
için eğitimle uyumlu `torch==2.8.0`, `transformers==4.57.1`,
`peft==0.17.1`, `accelerate` ve eğitimde kullanılan safetensors
ortamını kullan. Parquet için `pyarrow==21.0.0`; tokenizer/dönüştürücü için
`sentencepiece==0.2.1`, `protobuf==4.25.8` yardımcı bağımlılıkları gerekir.
CPU-only Torch kullanılabilir; bir sunucuya veya GPU yetkisine gerek yoktur.
Mevcut ortamın sürümlerini sessizce yükseltme; üretim için ayrı sanal ortam
kullan.

## 2. BF16 birleşimini oluştur

Eğitimden çıkan son **LoRA safetensors** adaptörünü, onu üretirken kullanılan
**aynı yerel snapshot dizini** ile birleştir. Kaynak dizinin `.aura-source.json`
kaydı tam Qwen revision içermeli; adaptörün PEFT yapılandırması aynı dizini
göstermeli. Temel ve adaptörü doğrulanmış, yalnız aynı hesap tarafından yazılan
özel alanda tut. Çıktı bir sonraki aşamanın girdisi olan HF safetensors
shard'ları, tokenizer, orijinal Apache 2.0 LICENSE ve (varsa) NOTICE dosyalarıdır. Kaynağın veya adaptörün üstüne yazılmaz.

```bash
python -B scripts/model_factory/produce_gguf.py merge \
  --base "$AURA_MF_ROOT/models/$QWEN_40_HANELI_COMMIT" \
  --adapter "$AURA_MF_ROOT/runs/ADAY/adapter" \
  --output "$AURA_MF_ROOT/merged-ADAY"
```

## 3. Importance Matrix ve iki nicemlemeyi üret

Hazırlanan Parquet'in, bağımsız kaydettiğin onaylı tam SHA-256 değerini kullan.
Üretim yalnız `calibration` satırlarını (en az sekiz) tokenizer'ın sohbet
şablonundan geçirir. Birkaç kısa örnek yeterli token üretmezse, daha geniş
onaylı kalibrasyon kümesi gerekir (en az dört dolu bağlam parçası). `train`, `validation` ve `test` örnekleri
matrise girmez. Aynı çalıştırma BF16 GGUF → imatrix → Q4_K_M ve Q5_K_M üretir.
Kalibrasyon metni, BF16 GGUF ve imatrix özel geçici dizinde kalır; aktarım
dizininde bulunmaz. Paket, imatrix metadata'sına yerel yol eklememek için
ara dosyaların sabit göreli adlarını kullanır.

```bash
python -B scripts/model_factory/produce_gguf.py quantize \
  --llama-src "$AURA_MF_ROOT/llama-b7580" \
  --build-dir "$AURA_MF_ROOT/llama-build" --merged "$AURA_MF_ROOT/merged-ADAY" \
  --dataset "$AURA_MF_ROOT/datasets/reviewed.parquet" \
  --dataset-sha256 "$ONAYLI_PARQUET_SHA256" --allow-license CC0-1.0 \
  --context 512 --chunks 32 --threads 4 --output "$AURA_MF_ROOT/transfer-ADAY"
```

Lisans listesini verine göre, yalnız onaylanmış kimliklerle ver. Çıktı dizini
önceden bulunmamalı ve normal bir Linux dosya sisteminde olmalı. İş bir hata
verirse manifesti olmayan kısmi çıktı teslim sayılmaz; hata nedenini düzeltip
yeni dizin adı seç. Komutlar internet üzerinden ağırlık yüklemez, gerçek
çıkarım değerlendirmesi yapmaz ve Oracle'a hiçbir veri göndermez.

## 4. Aktarma öncesinde ve sonrasında dosyaları doğrula

Üretimin son satırındaki `manifest_sha256` değerini bağımsız güvenilir
kayıtta sakla; hedefte manifestten yeniden hesaplamak doğrulama değildir.
Onaylı aktarımda yalnız iki GGUF, bunların iki Modelfile'ı ve JSON manifesti
orijinal LICENSE, varsa NOTICE ve model değişiklik kaydıyla birlikte
taşınır. Aktarma ayrı kullanıcı kararıdır ve betik bunu yapmaz.

```bash
python -B scripts/model_factory/produce_gguf.py verify-transfer \
  --directory "$AURA_MF_ROOT/transfer-ADAY" --manifest-sha256 "$ONAYLI_MANIFEST_SHA256"
```

Bu çıktı bayt bütünlüğünü kanıtlar; Türkçe kalitesini, ARM64 belleğini,
gerçek çalışma hızını veya sahibinin kabulünü kanıtlamaz. Sonra yetkili
yerel Ollama ortamında aday model adıyla `ollama create aura-qwen3-4b-q4-aday
-f Modelfile.Q4_K_M` (aktarım klasöründe) çalıştırılır. Mevcut çalışan
modeli değiştirmeden taban, Q4 ve Q5 aynı ayrı test istemleriyle
karşılaştırılmalı; gerçek değerlendirme yapılmadan yayınlanmamalıdır.

`--runtime-context` Ollama'da açılan bağlamın üst sınırını ayarlar (varsayılan
4096); kalibrasyonun `--context` değerinden ayrıdır. Modelfile yalnızca
düz sistem/kullanıcı/asistan sohbeti içindir. Tool çağrısı, multimodal
iş veya mevcut MCP yetki kontrollerini değiştiren bir davranış eklemez.

Sabit kaynaklar:
[llama.cpp b7580 Importance Matrix](https://github.com/ggml-org/llama.cpp/blob/2d6c00a9b8bb4d72f4f43c6521ff1061088e2c2c/tools/imatrix/README.md),
[PEFT yerel birleştirme](https://huggingface.co/docs/peft/package_reference/peft_model),
[Ollama GGUF içe aktarma](https://docs.ollama.com/import).
