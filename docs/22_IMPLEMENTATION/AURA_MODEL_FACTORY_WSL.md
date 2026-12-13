# Model Factory: Windows D: üzerinde ayrı Ubuntu WSL2 kurulumu

Bu giriş noktası yalnızca **yeni** `AURA-Model-Factory` dağıtımını
`D:\aura-model-factory\wsl` içine alır. Mevcut Ubuntu, Docker Desktop,
Hyper-V, AURA veya Derin klasörlerini hedef almaz; SSD temizlemez ve dağıtım
silmez. WSL’nin olağan Windows kayıt defteri kaydı içe aktarmanın bir
parçasıdır; dağıtımın VHDX’i ve çalışma dosyalarının hedefi D:’dir. Bu
giriş noktası canlı Windows üzerinde henüz doğrulanmadı.

## Hazırlık

- 64 bit Windows, çalışır durumda WSL2, normal bir NTFS D: bölümü ve
  en az 100 GiB boş alan gerekir. Bu alt sınır kurulum güvenlik eşiğidir;
  modellerin, ara GGUF dosyalarının ve checkpoint'lerin toplam disk
  kullanımını ölçmez.
- Ubuntu'nun WSL için yayımladığı güvenilir x64 kök dosya sistemi arşivini
  elle D: üstüne al. Dosyanın sürümünü ve **resmî yayımdan bağımsız
  doğruladığın SHA-256** değerini kaydet. Betik Ubuntu imajı indirmez veya
  yalnızca uzantıya bakarak Ubuntu/sürüm doğrulaması iddia etmez.
- WSL'nin varsayılan swap yolu C: olabilir. Mevcut `.wslconfig` içinde
  `[wsl2]` altında `swap=0` veya `D:\aura-model-factory` altında daha önce
  hazırlanmış normal bir swap dosyası gerekir. `swapFile` için Microsoft'un
  çift ters eğik çizgi biçimini kullan. Bu ayar **tüm WSL2 dağıtımlarını**
  etkiler. AURA betiği ayarı yazmaz, WSL'yi kapatmaz ve çalışan WSL/Docker
  varsa kurulum yapmaz. Global ayar eksikse ayrı, onaylı bir bakım adımıdır.

Microsoft kaynakları: [WSL komutları](https://learn.microsoft.com/en-us/windows/wsl/basic-commands)
ve [WSL yapılandırması](https://learn.microsoft.com/en-us/windows/wsl/wsl-config).

## Tek giriş noktası

D: üzerindeki incelemiş olduğun AURA kaynak klasöründen, 64 bit PowerShell'de:

```powershell
$rootfs = 'D:\indirilenler\ubuntu-rootfs.tar.gz'
$sha256 = 'BURAYA_AYRI_DOGRULANMIS_64_HEX_SHA256_DEGERI'
.\scripts\model_factory\Install-AuraModelFactory.ps1 -UbuntuRootfs $rootfs -RootfsSha256 $sha256
```

Bu komut yazmaz. Uygulamak için **aynı komuta** `-Apply` ekle. Önizleme için
`-Apply -WhatIf` de kullanılabilir. Kayıt adı veya hedef yol varsa durur.
Arşiv özeti eşleşmiyorsa kayıt veya klasör oluşturmaz. Başarısız bir WSL
içe aktarmasından kalmış parçaları kendiliğinden silmez. Başarıdan sonra
Windows kayıt defterindeki WSL sürümü/yolu ve D: üzerindeki VHDX kontrol edilir.

Paylaşılan `input` ve `output` klasörleri Windows'ta
`D:\aura-model-factory`, WSL'de `/mnt/d/aura-model-factory` altındadır. Eğitim
ortamı, model anlık görüntüleri, önbellek ve checkpoint'ler için WSL'nin
D: üstündeki **ext4 VHDX** içini kullan; paylaşılan Windows yolunu yalnız
girdi/çıktı aktarımı için kullan. Bu adım Ubuntu'da komut çalıştırmaz veya
sürücü/CUDA/Python kurmaz. GPU görünürlüğü, VRAM sınırı ve gerçek eğitim,
ayrı yerel kabul adımlarıdır.
