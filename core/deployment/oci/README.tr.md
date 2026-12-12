# Oracle Cloud Ampere A1: ilk AURA Core kurulumu

Bu profil **Ubuntu/Oracle Linux ARM64, 2 OCPU ve 12 GB RAM için başlangıç adayıdır**. Gerçek OCI kapasitesi, ARM64 çalışma ve gecikme sonuçlarını kurulumdan önce geçmiş sayma. Core Linux'ta bir servis; Windows kamera, mikrofon ve HUD kullanıcının istemcisinde kalır. Derin/render, 27B yerel çıkarım, uzaktan dosya/masaüstü kontrolü ve herkese açık erişim bu profilde yok.

## 1. Makine ve bağımlılıklar

- OCI'de ana bölge içinde Always Free olarak işaretli Ampere A1, 2 OCPU, 12 GB ve ARM64 imajı seç. İşlemci mimarisini `uname -m` ile kontrol et: `aarch64` beklenir. x86 imaj veya makine seçme.
- Python 3.13 ve uv'yi güvenilir paket kaynağından kur. Test edilen AURA sürümünü `/opt/aura/JAS` konumuna al; başka bir canlı kurulumun üzerine yazma.
- `cd /opt/aura/JAS/core && uv sync --frozen --no-dev --python 3.13` çalıştır. Kurulumda mevcut kilit dosyasını değiştirerek sorun gizleme. Bu kilit isteğe bağlı ses yollarının çok büyük bağımlılıklarını da içerir; baştan disk alanını kontrol et. ARM64 wheel bulunmazsa söz konusu paketi ve hatayı kaydet. Çapraz çözümleme native çalışma testi değildir. İlk profil metin ağırlıklıdır; mevcut kilitteki ses/video çözme bağımlılıklarına ilişkin yayımlanmış geri çekme uyarıları giderilmeden güvenilmeyen ses/video yüklemelerini açma.
- Kullanılacak Ollama örneğini ayrıca hazırla. İlk kapasite denemesinde küçük bir model kullan veya onaylı bir çıkarım hizmetine özel bağlantı kur. Sebepsiz model indirilmez; örnek ayar Ollama'yı veya modeli kurmaz. Ollama'nın kullandığı kaynaklar Core servis sınırına dahil değildir.

## 2. Loopback servis kurulumu

AURA'nın gerçek giriş noktası `python -m aura_core` ağ dinlemesini loopback ile sınırlar. Bu korumayı kaldırma; ilk erişim yönetim makinesinden SSH tüneli üzerinden olmalı.

```sh
sudo groupadd --system aura-core
sudo useradd --system --gid aura-core --home-dir /var/lib/aura-core \
  --shell /usr/sbin/nologin aura-core
sudo install -d -m 0750 /etc/aura
sudo install -m 0600 /opt/aura/JAS/core/deployment/oci/core-a1.env.example /etc/aura/core-a1.env
sudoedit /etc/aura/core-a1.env
```

Hesap veya grup zaten varsa o oluşturma komutunu tekrarlama. Env dosyasında `AURA_API_BEARER_TOKEN` için yeni bir `openssl rand -hex 32` çıktısı kullan; terminal kaydı, repo veya tarayıcı JavaScript'ine koyma. Model adını ve iki Ollama URL'sini doğrula. AURA kod dizini servis kullanıcısına okunabilir ama yazılamaz olmalı. Veriler sistem servisinin açtığı `/var/lib/aura-core` altında kalır.

```sh
sudo install -m 0644 /opt/aura/JAS/core/deployment/oci/aura-core-a1.service /etc/systemd/system/aura-core-a1.service
sudo systemctl daemon-reload
sudo systemctl enable --now aura-core-a1.service
systemctl is-active aura-core-a1.service
journalctl -u aura-core-a1.service -n 40 --no-pager
/opt/aura/JAS/core/.venv/bin/python /opt/aura/JAS/core/deployment/oci/oci_core_probe.py live
/opt/aura/JAS/core/.venv/bin/python /opt/aura/JAS/core/deployment/oci/oci_core_probe.py ready
```

Port ilk ayardan farklıysa probe için de `AURA_CORE_PORT` kullan. `live` Core'un HTTP yanıtını, `ready` mevcut Core'un Ollama hazır olma denetimini gösterir. İkisi de gerçek bir uçtan uca Türkçe yanıtın yerine geçmez.

OCI ve işletim sistemi güvenlik kurallarında 8000, 11434 veya depolama portlarını internete açma. İstemciden bağlantı örneği (SSH hesabı ve sunucu adını değiştir):

```sh
ssh -N -L 18000:127.0.0.1:8000 OWNER@OCI_HOST
curl --fail http://127.0.0.1:18000/api/health/live
curl --fail http://127.0.0.1:18000/api/health/ready
```

## 3. A1 üzerinde gerçek kabul

1. Yeniden başlatma sonrası iki kontrol çalışsın. `ss -lnt` Core'un yalnızca loopback dinlediğini göstersin.
2. Kurulumun sahibine ait istemciden yeni bir Türkçe mesajla gerçek yanıt üret; gönderimden ilk parçaya gecikme ve toplam süreyi kayıt altına al. Windows/mikrofon testi ayrı raporlanır.
3. Boşta ve en az üç gerçek istek boyunca `systemctl show aura-core-a1 -p MemoryCurrent -p MemoryPeak` ve `free -h` ile hem Core hem sunucunun belleğini kaydet. OOM veya tekrar başlatma olmamalı; Ollama modelini aynı makinede çalıştırıyorsan ayrıca izle. Bir saniyelik hedef bu ölçüm olmadan doğrulanmaz.
4. İlk kurulum yerel SQLite ile izole. Mevcut PostgreSQL/S3 verisini taşımaz ve boş depoyu eski verinin yerine koymaz. Çok cihazlı üretim, TLS korumalı istemci geçidi, kalıcı yedekleme ve PostgreSQL/S3 geçişi ayrı kabul adımlarıdır.
5. Sorun çıkarsa `sudo systemctl disable --now aura-core-a1.service` ile yalnızca bu servisi durdur. Durum/veri dizinini silme; eski kurulum veya servis olduğu gibi kalır.

Kaynak: [Oracle Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm).
