# DERİN — PARALEL AAA DİJİTAL İNSAN ÜRETİM YOL HARİTASI

**Sürüm:** 1.0 — Değerlendirme taslağı  
**Tarih:** 29 Aralık 2026  
**Üretim ortamı:** Unreal Engine 5.9, Blender, Oracle Cloud NVIDIA A10  
**Nihai hedef:** 100/100 sinematik ve gerçek zamanlı etkileşimli dijital insan; yeniden kullanılabilir AURA Character Factory.

---

## Bağlayıcı çalışma kuralları

1. **Tek görev kaynağı.** Friday, Derin’de her geliştirmeden önce `ArdaNTM/AURA` deposunun `docs/karakter-gorevler` dalındaki bu dosyayı okur. Yalnız buradaki görevleri ve kuralları uygular; kendi kendine yeni görev, kapsam veya çalışma kuralı eklemez. Bu bölüm, aşağıdaki genel çalışma ve raporlama tarifleriyle çelişirse önceliklidir.
2. **Her işçinin aşamalarını sırayla tamamla.** Her işçi Aşama 1’den başlar ve kendi ilk açık, istisna olmayan hazır görevinden ilerler. Kendi aşamasındaki görevleri tamamlayan işçi, diğer işçilerin bitmesini beklemeden kendi sonraki aşamasındaki bağımlılıkları hazır olan görevlerine geçer. İşçiler bağımsız görevleri farklı aşamalarda da paralel yürütür; gerekli bağımlılıkları ve kaynak sınırlarını atlamaz. Bir aşama ancak o aşamanın tüm istisna dışı görevleri ve birleşik adayın gerekli kontrolleri tamamlandığında bütün olarak tamamlanmış sayılır; birleştirme ve nihai kabul kuralları değişmez.
3. **Dosyayı koru.** Arda açıkça istemedikçe bu dosyanın metnini, sırasını, yapısını, görevlerini, puanlarını veya kurallarını değiştirme. Yalnız kendi bitiş koşulu kanıtlanan görevin mevcut `[ ]` kutusunu `[x]` yap; işaretli görevi tekrarlama. İlerleme, kanıt, puan, işçi durumu ve cihaz testlerini bu dosyanın dışında takip et.
4. **İstisnayı açık bırak.** Mevcut izin ve kaynaklarla giderilemeyen dış engelde mevcut görev satırına `İSTİSNA` ve kısa gerekçe ekle; kutuyu açık bırak ve sıradaki uygun işe geç. Düzeltilebilir hataları atlama. Açık istisnayı tamamlanmış veya kabul edilmiş sayma.
5. **Önce geliştirme, sonra kabul.** Her küçük değişiklikte kapsamlı test tekrarlama; gereken dar kontrolleri yap. Aşama sonunda bütünleşik adayı doğrula. Bağımsız 21 kriterin her biri kanıtlanmadan 100/100 veya üretime hazır deme.
6. **Kısa ve gerektiğinde iletişim.** Karakter ve Derin ile ilgili bütün teknik danışma, mimari karar ve hızlandırma mesajlarını yalnız **Derin Geliştirme Devamı** sohbetine ilet. Proje Durumu İncelemesi yalnız AURA içindir. Aynı teknik sorun üç çözüm denemesinden sonra sürüyorsa, mimari karar gerekiyorsa veya ölçülen geliştirme hızı düşüyorsa denenen işi, gizli bilgi içermeyen hatayı, son gerçek ölçümü, önerilen çözümü ve tek net karar sorusunu ilet; bağımsız izinli işe devam et. Yararlı olduğunda son gerçek karşılaştırma görselleriyle tavsiye iste. Fiziksel testleri ayrı bir listede biriktir, Arda istemedikçe bildirim gönderme.
7. **Yetki ve kaynak sınırı.** Geliştirmeyi yalıtılmış dallarda ve mevcut izinlerle yürüt. Derin için A10 bir hedef ortamdır; bu dosya ücretli GPU başlatma veya kullanma, altyapı değişikliği ya da üretim dağıtımı izni değildir. Birleştirme için PR yalnız ilgili aşamayı içermeli, istisna dışı görevler bitmeli ve gerekli kontroller yeşil olmalıdır. Belgeli dış istisna tek başına engel değildir. AURA için verilmiş otomatik birleştirme onayı Derin’e taşınmaz; Derin’de ana dala yazma veya birleştirme için ayrıca Arda’nın onayını al. Birleşme olursa GitHub’da doğrula.
8. **Kesintisiz, önceden doldurulan geliştirme kuyruğu.** Her sekiz işçi kendi aşamasındaki sıradaki hazır işi önceden hazırlayıp kuyruğa alır. İş tamamlanır tamamlanmaz bağımlılıkları ve kaynak bütçesi izin veren sonraki hazır iş otomatik başlar; kullanıcıdan yeni bir «devam et» komutu veya gereksiz bekleme beklenmez. GPU işi sıradaysa hazır CPU işi ilerler; bir aday başarısız olduğunda gerekçesini kaydet, düzeltilebilir hatayı ayır ve diğer işçileri durdurma. İşlerin gerçek bağımlılıkları, tek paylaşılan ikili paket yazıcısı, seri UBT derlemesi ve güvenlik sınırları korunur. Verimli gerçek yük bulunduğunda GPU belleğini yaklaşık 15–20 GiB aktif kullanımda tut; ölçülen kapasiteye göre en fazla sekiz bağımsız render, 21 GiB VRAM üst güvenlik eşiği, en az 40 GiB RAM ve 10 GiB ana disk rezervi kullan. Yapay yük üretme. Yeni geçici çıktılar ve renderlar için Derin’e ayrılmış doğrulanmış ek alanı kullan; ayrılmamış rezerv ve özgün kaynaklar korunur.
9. **Teknik tavsiyeyi uygulama ve kanıtla.** Derin Geliştirme Devamı sohbetinden alınan, bu dosyanın kapsamı ve Arda’nın izinleriyle uyumlu, önemli ve uygulanabilir yöntemleri mevcut göreve taşı; tavsiye uğruna yeni kapsam veya kabul ölçütü icat etme. Aynı editör oturumunda uygun işleri grupla, bağımsız salt okunur renderları paralel yürüt, gereksiz açılış/derleme/tekrar testlerinden kaçın. Ölçülen görünür lif kimliği ve gerçek çalışma zamanı hazırlığı doğrulanmadan yeni saç yoğunluk/genişlik/geometri taraması yapma; saç yüklenmeden alınan kareleri kabul etme. Özgün Groom ile güncel Groom'u, kendi uyumlu binding'leri, saç materyali ve nötr Hair-shading teşhis karşılaştırmasıyla eş kamera/poz/ışıkta ayır; tam aktif lif sayısı kusuru gidermediyse yeni yoğunluk veya geometri varyantlarını tekrarlama. Projeksiyon kapsamı yüksek olduğu halde gerçek örtü yetersizse yeni kök eklemeyi durdur; hedef lifleri ayrı marker renkleri ve görüntülendiği bilinen pozitif kontrol ile gerçek renderda ayır. Marker doğru bölgede fakat örtü yetersizse yalnız mevcut hedef liflerin orta/üst segmentlerini sağlıklı komşu 3B yörüngelere göre düzenle. Arda'nın açık talimatıyla, İ4 için marker/yörünge teşhisiyle birlikte 138 ilavenin üzerinde yalnız kanıtlanmış açık bölgede kaynak uyumlu daha yoğun ayrı aday paralel geliştirilebilir; iki adayın özgün kaynakları korunur, her biri bağımsız eş koşullu görsel kontrolden geçer ve yalnız iki ayrı olumlu sonuç varsa birleşik adayda birleştirilir. Global yoğunluk taraması yapılmaz. Kâkül/şakak görünür sınırı kaynak uç düzenlemesine rağmen değişmiyorsa yeni lif/trim denemesini durdur; aynı kamera ve pozda geçici gerçek Groom teşhis materyaliyle component kimliği, eğri boyunca U, Root UV ve mevcutsa Clump ID katkısını ölç. Karışık pikselden kesin lif kimliği çıkarma. Görünür sınırın orta segmentten geldiği ve özgün-kaynak hacim daralması doğrulandığında yalnız bu gerçek tutamların kaynak eğriliğini/kesit hacmini kökleri sabit tutarak geri kazandır; beyaz alan cyan deri değişimine tepki vermiyorsa yerel saç yansımasını ayır. Aynı kimlik ve UV için gerçek yetkili yüksek çözünürlük BaseColor kaynağında ölçülebilir detay kaybı yoksa sentetik yükseltme veya harici doku deneme. Parlak açıklıklarda gerçek yüzey açıklığını, shading'i ve binding/deformasyonu ayrı doğrula; özgün kurulum A1 görünümünü geri getiriyorsa onu izole birleşik adaya taşı. Çekimi sabit bekleme süresine değil, beklenen Groom/binding/LOD/aktif lif/materyal ile gerçek render edilmiş kararlı silüet hazır olmasına bağla; başlangıç saçsız karelerini başarısızlık olarak kaydet. Önce eş koşullarda gerçek gözlemi doğrula; yeni adayları ayrı geliştir, sadece geçen bileşenleri birleşik sahneye bağla. A1 cilt aktivasyonu, saç silüeti, gerçek oyun açılışı, kaynak bütünlüğü ve geri alma yolunu koru; tamamlanmamış A2 deneylerini A1 birleşik kabulüne karıştırma. Native rig/animasyon komutu etkisiz kalırsa yeni solver veya geniş test yerine gerçek runtime node kimliği, solver girişi/çıkışı, output aktarımı ve final component pozunu aynı değerlendirme anında ölç; ilk başarısız aktarım noktasını düzelt. AnyThread ölçümünde yalnız önceden ayrılmış sayısal gözlemi topla, ağır işlemleri callback dışında yürüt; gerçek kemik hareketi yoksa tam skin taramasını tekrarlama. Gerekli kontrolleri atlama ve tamamlanmamış görevi tikleme. İleride alınan önemli yeni teknik tavsiyeleri, Arda’nın bu açık talimatı kapsamında, yalnız bu çalışma kuralları bölümüne gerektiğinde dar ve çelişkisiz bir ek olarak kaydet; görevleri, sıralamayı, bitiş koşullarını ve puanları değiştirme.

---

## 1. Projenin amacı

Derin, yalnızca elle hazırlanmış yüksek kaliteli bir 3B karakter olmayacaktır. AURA'nın bağımsız olarak yeni karakterler oluşturabildiği, düzenleyebildiği, canlandırabildiği ve doğrulayabildiği üretim sisteminin referans karakteri olacaktır.

Temel kalite hedefleri:

- Modern AAA oyun karakterleriyle karşılaştırılabilir görsel gerçekçilik.
- Doğal yüz ve beden anatomisi.
- Gerçekçi saç, cilt, göz ve kumaş materyalleri.
- Tam kapsamlı yüz ve beden animasyonu.
- Gerçek zamanlı konuşma ve doğal davranış.
- 1080p çözünürlükte kararlı 60 FPS.
- Yeniden üretilebilir karakter geliştirme süreçleri.
- Özgün 21 kabul kategorisinin her birinde bağımsız 100/100.

**Ortalama puanın 100 olması yeterli değildir. Bütün kabul kategorileri ayrı ayrı tamamlanmalıdır.**

---

## 2. Mevcut durum ve başlangıç puanları

### 2.1 Gerçekte çalışan bileşenler

- [x] 299 paketli High karakterin bağımsız Unreal oyun sürecinde çalışması.
- [x] Native yüz kontrollerinin belirli ifadelerde gerçek oyunda çalışması.
- [x] Göz kırpma, çene açma ve nötre dönüş.
- [x] High karakter üzerinde beden animasyonu.
- [x] Özgün Groom saç kaynaklarının korunması.
- [x] Özgün kâkül ve at kuyruğundan 272 saç kartı oluşturulması.
- [x] Saçın kafa kemiğine göre konumlandırılmasındaki yaklaşık 154 cm kaymanın giderilmesi.
- [x] Türkçe ve İngilizce kayıtların bağımsız Unreal oyununda oynatılması.
- [x] Yetkili AURA Gateway çağrısıyla Blender ve FBX varlıklarının üretilmesi.
- [x] Yetkisiz karakter üretim çağrılarının reddedilmesi.
- [x] Optimize edilmiş adayda 10 dakika 21 saniyelik 1080p oyun ölçümü.

Bu kutular, belirtilen kısmi işlevlerin doğrulandığını gösterir; ilgili kategorinin tamamen kabul edildiği anlamına gelmez.

### 2.2 Kısmen çalışan veya henüz kabul edilmemiş bileşenler

- Tam yüz ifadeleri ve karma mimikler.
- Kornea, göz kapağı ve tearline temasları.
- Ağız içi anatomisi ve dinamik diş kesişmeleri.
- El ve parmak deformasyonları.
- Özgün saçın yüksek kaliteli gerçek zamanlı temsili.
- Bağımsız at kuyruğu hareketi ve beden çarpışmaları.
- Bot, ayak ve zemin teması.
- Dinamik kıyafet fiziği.
- Tam vücut IK/FK ve animasyon geçişleri.
- Fiziksel ses–görüntü senkronizasyonu.
- Canlı AURA konuşma entegrasyonu.
- Kararlı 60 FPS.
- Tam High üretim derlemesi.

### 2.3 Eksik veya yeterli uçtan uca kanıtı bulunmayan bileşenler

- [ ] Tamamlanmış sinematik ve etkileşimli üretim adayı.
- [ ] Bağımsız tariften eksiksiz, rig'li ve animasyonlu yeni karakter üretimi.
- [ ] Bütün yüz ve beden kontrollerinin birleşik kabulü.
- [ ] Uzun süreli canlı konuşma ve doğal davranış kabulü.
- [ ] Saç ve kumaş fiziğinin birlikte çalıştığı tam performans kabulü.
- [ ] 21/21 nihai üretim kabulü.

### 2.4 Başlangıç puan tablosu

Aşağıdaki puanlar mühendislik tahminidir. Resmî kabul puanları değildir.

| İşçi | Uzmanlık | Tahmini puan | Belirsizlik | Dayanak |
|---|---|---:|---|---|
| İ1 | Gövde ve topoloji | 86/100 | Orta | High beden çalışıyor; dinamik ayak teması ve deformasyon eksik. |
| İ2 | Yüz, mimik ve konuşma | 85/100 | Orta | Native yüz ve konuşma kayıtları var; tüm ifadeler ve canlı senkron eksik. |
| İ3 | Cilt ve materyal | 89/100 | Orta | Altı ışık düzeninde inceleme ve materyal iyileştirmeleri var. |
| İ4 | Saç, kaş ve kirpik | 79/100 | Yüksek | Özgün saç korunuyor; optimize saçta görünür kalite gerilemesi ve fizik açıkları var. |
| İ5 | Kıyafet ve kumaş | 73/100 | Yüksek | Bot uyarlaması var; bilek boşlukları, zemin ve kumaş çarpışmaları açık. |
| İ6 | Rig ve animasyon | 81/100 | Orta | Native animasyonlar çalışıyor; tam IK, geçiş ve doğal davranış eksik. |
| İ7 | Sahne ve performans | 82/100 | Orta | Optimize adayda ortalama 70,60 FPS; kararlı 60 FPS geçilmedi. |
| İ8 | Entegrasyon ve otomasyon | 72/100 | Yüksek | Yetkili varlık üretimi ve bağımsız karakter önizlemesi var; tam fabrika kabulü yok. |

**Resmî yerel kabul matrisi:** 0/21 PASS.

21 Aralık sonrasındaki geliştirme kayıtları, ilgili kanıt dosyaları yeniden ilişkilendirilerek başlangıç kontrolünde değerlendirilecektir. Doğrulanmış yeni kazanımlar korunacak ve gereksiz yere yeniden geliştirilmeyecektir.

---

## 3. Oracle A10 kaynak yönetimi

### 3.1 Donanım

- NVIDIA A10: 24 GB GDDR6 VRAM.
- Sistem belleği: 240 GB RAM.
- İşlemci kapasitesi: sunucuda ölçülerek doğrulanacak.
- Depolama ve kullanılabilir disk kapasitesi: çalışma başlangıcında ölçülecek.

Oracle A10, ana geliştirme, ağır üretim, GPU hesaplama, render ve simülasyon ortamı olacaktır.

Mevcut kabul matrisinde yerel GTX 1660 Ti için tanımlanmış performans koşulları varsa ayrıca korunacaktır. A10 üzerinde başarılı sonuç alınması, yerel donanım kabulünün yerine geçmeyecektir.

### 3.2 Kaynak bütçesi

Başlangıçta önerilen toplam sınırlar:

| Kaynak | Kullanılabilir | Çalışma hedefi | Güvenlik payı |
|---|---:|---:|---:|
| GPU VRAM | 24 GB | 18–21 GB | 3–6 GB |
| Sistem RAM | 240 GB | En fazla 192–200 GB | 40–48 GB |
| GPU hesaplama | %100 | Ağır işlerde mümkün olan en yüksek verim | Dinamik |
| CPU | Ölçülecek | Tüm işçilere kontrollü dağıtım | Sistem ve koordinatör payı |

İş yükü gerektirdiğinde GPU ve sistem RAM bütçeleri bölüştürülecektir. Belleği yalnızca yüksek kullanım göstermek amacıyla doldurmak yasaktır.

### 3.3 Görev kaynak sınıfları

Her görev, aşağıdaki kaynak profillerinden biriyle başlatılacaktır.

| Profil | VRAM rezervi | RAM başlangıç bütçesi | Kullanım |
|---|---:|---:|---|
| C0 | 0 GB | 8–16 GB | Kod, manifest, geometri analizi, teknik doğrulama |
| C1 | 0 GB | 16–32 GB | Headless modelleme, rig, UV, toplu CPU simülasyonu |
| G1 | 2–4 GB | 12–20 GB | Küçük sahne, materyal ve animasyon önizlemesi |
| G2 | 4–8 GB | 20–32 GB | Orta ölçekli GPU üretimi ve render |
| G3 | 8–12 GB | 32–48 GB | Ağır doku, Groom, kumaş ve GPU hesaplaması |
| G4 | 12–20 GB | 48–96 GB | Tam karakter derleme, ağır render, birleşik kabul |

Bu değerler ölçülmüş zorunlu tüketimler değil, başlangıç rezervasyonlarıdır. Gerçek tepe tüketimine göre otomatik ayarlanacaktır.

### 3.4 Paralel yürütme kuralları

- [ ] Kaynak denetimli sekiz işçi mimarisini kur.
- [ ] CPU, sistem belleği, VRAM, GPU kullanımı ve disk I/O ölçümlerini topla.
- [ ] Bir işçinin aşırı kaynak tüketmesinin diğer işçileri durdurmasını önle.
- [ ] GPU rezervasyonu dolduğunda işçiyi GPU gerektirmeyen sıradaki göreve yönlendir.
- [ ] G4 sınıfı işleri gerektiğinde GPU üzerinde tek başına çalıştır.
- [ ] CPU ağırlıklı işçilerin ağır GPU işi devam ederken üretim yapmasını sağla.
- [ ] OOM oluşmadan önce yeni iş kabulünü durduran bellek koruması oluştur.
- [ ] Başarısız veya yarıda kesilmiş işi kalıcı kontrol noktasından devam ettir.
- [ ] 1, 2, 4, 6 ve 8 aktif işçiyle toplam üretim kapasitesini ölç.
- [ ] İşi hızlandırmayan gereksiz Unreal Editor kopyalarını kapat; headless işlem ve commandlet kullan.

Sekiz işçinin aynı anda aktif olması, sekiz ağır Unreal render işleminin aynı anda çalışması anlamına gelmez.

---

## 4. İşçi sorumlulukları ve izolasyon

| İşçi | Sorumlu alan | Teslim edeceği çıktı |
|---|---|---|
| İ1 | Ana gövde ve topoloji | Gövde ağı, UV, deformasyon düzeltmeleri |
| İ2 | Yüz, mimik ve konuşma | Yüz kontrolleri, blendshape/rig eşlemesi, viseme ve konuşma sürücüsü |
| İ3 | Cilt ve materyal | Doku kaynakları, shader, materyal parametreleri |
| İ4 | Saç, kaş ve kirpik | Groom, hair card, saç atlası, saç fiziği |
| İ5 | Kıyafet ve kumaş | Kıyafet ağı, ayakkabı, fizik ve çarpışma verileri |
| İ6 | Rig ve ikincil hareketler | İskelet, IK/FK, animasyon ve doğal davranış |
| İ7 | Aydınlatma, kamera ve sahne | Sahne profilleri, görüntü kalitesi ve performans optimizasyonu |
| İ8 | Otomatik kalite ve birleştirme | Sürümlü entegrasyon, üretim hattı ve kabul kayıtları |

### 4.1 Ortak dosya kuralları

- Her işçi kendisine ait izole çalışma dalında ve ayrı çalışma dizininde çalışır.
- Ana High karakter ve özgün kaynaklar salt okunur referans olarak korunur.
- İşçiler birbirlerinin Blender, Unreal veya ikili varlık dosyalarını doğrudan değiştirmez.
- Aynı iskelet, DNA, mesh veya materyal üzerinde çakışan değişiklikler kontrollü entegrasyonla birleştirilir.
- Ana karakter sahnesini yalnız İ8 birleştirir.
- İşçinin ürettiği aday, ana karakterin yerine kendiliğinden geçmez.
- İşçiler ilk olarak sabitlenmiş ortak referansı kullanır; diğer işçinin güncel çıktısını beklemek zorunda kalmaz.
- Yeni bağımlılık çıktısı hazırlandığında yalnız gerekli uyarlama yeniden çalıştırılır.
- Paylaşılan kaynak önbelleği kullanılabilir; değiştirilebilir proje ve çıktı dizinleri ayrı tutulur.
- İ8, varlık sürümlerini ve ortak bağımlılıkları kayıt altına alır.

### 4.2 Görev seçimi

Her görev:

- Benzersiz görev kimliği.
- Sorumlu işçi.
- Değiştirilecek bileşen.
- Kaynak profili.
- Girdi ve bağımlılık.
- Somut teslim koşulu.
- Kanıt konumu.
- Durum bilgisi.

içermelidir.

Görev durumları:

- `NOT_STARTED`
- `READY`
- `IN_PROGRESS`
- `BLOCKED`
- `CANDIDATE_READY`
- `INTEGRATED`
- `ACCEPTED`

Bir işçi engellenen görevde beklemez; kendi alanındaki sıradaki `READY` görevini seçer. Gerçek engel ve gerekli bağımlılık kaydedilir.

---

## 5. Paralel kilometre taşları

Puanlar yol haritası hedefidir. Resmî 100/100 kabulünün yerine geçmez.

| İşçi | Başlangıç | Aşama 1 | Aşama 2 | Aşama 3 | Aşama 4 | Final |
|---|---:|---:|---:|---:|---:|---:|
| İ1 | 86 | 90 | 94 | 97 | 99 | 100 |
| İ2 | 85 | 90 | 95 | 97 | 99 | 100 |
| İ3 | 89 | 92 | 95 | 97 | 99 | 100 |
| İ4 | 79 | 88 | 94 | 97 | 99 | 100 |
| İ5 | 73 | 83 | 91 | 96 | 99 | 100 |
| İ6 | 81 | 87 | 93 | 97 | 99 | 100 |
| İ7 | 82 | 87 | 93 | 96 | 99 | 100 |
| İ8 | 72 | 83 | 90 | 96 | 99 | 100 |

Başlangıçta önce çalışan karakterin kalitesini geri kazanmak, ardından görünümü iyileştirmek, sonra fiziksel hareketleri tamamlamak ve en sonunda üretim kararlılığını doğrulamak hedeflenir.

İşçiler aynı aşamadaki bağımsız görevlerde birbirini beklemez. Sonraki aşamaya geçiş için yukarıdaki bağlayıcı çalışma kuralları uygulanır.

---

# AŞAMA 1 — Çalışan referansın korunması ve görsel gerilemelerin giderilmesi

**Puan hedefi:** İşçi bazında mevcut 72–89 puanlık tahminlerden 83–92 aralığına ilerleme.

**Somut sonuç:** Derin, tekrar doğru saç silüetine sahip, doğru pozlanmış, anatomik olarak okunabilir ve bütün temel parçaları aynı sahnede çalışan bir karakter haline gelir.

Bu aşamada kapsamlı nihai kabul yapılmaz. Yalnız sonraki geliştirmeyi mümkün kılacak küçük teknik kontroller uygulanır.

## İ1 — Ana gövde ve topoloji

- [x] **A1-İ1-01:** Mevcut High gövde geometrisini ve UV'lerini koru; omuz, dirsek, diz, bilek ve ayak deformasyonlarını belirle, yalnız sorunlu bölgeler için düzeltilebilir aday oluştur. **Kaynak:** C1 + kısa G1. **Bağımlılık:** Sabit High referansı; İ6 iskelet sözleşmesi. **Bitiş:** Nötr, yürüyüş ve kol kaldırma pozlarında kimlik, beden oranı ve UV bütünlüğü korunmuş çalışan gövde.

## İ2 — Yüz, mimik ve konuşma

- [x] **A1-İ2-01:** Mevcut yüz DNA'sını ve native kontrolleri koruyarak göz kapağı, ağız kapanışı ve belirgin gülümseme kusurlarını düzelt; kayıtlı konuşma sürücüsünü yeni yüz adayına bağla. **Kaynak:** C1 + G1. **Bağımlılık:** İ6 yüz kontrol sözleşmesi. **Bitiş:** Göz kırpma, açık çene, gülümseme ve kısa konuşma gerçek oyun önizlemesinde çalışır; mevcut yüz kimliği bozulmaz.

## İ3 — Cilt ve materyal

- [x] **A1-İ3-01:** Korunan cilt materyallerini incele; yapay parlama, aşırı pürüzsüz görünüm ve ton geçişlerini düzelt. Önce mevcut kaynak çözünürlüğünü ve UV bölgelerini belirle. **Kaynak:** G2. **Bağımlılık:** İ1 sabit UV; İ7 nötr ışık. **Bitiş:** Burun, yanak ve alın bölgeleri doğal ışık tepkisi verir; mevcut detaylar kaybolmaz.

## İ4 — Saç, kaş ve kirpik

- [ ] **A1-İ4-01:** Özgün lifli Groom ile son optimize saçın eş koşullu karşılaştırmasını kullan; kask benzeri yüzeyi, kalıp kâkülü, tepe açıklıklarını ve kuyruk bağı gerilemesini gider. Gerçek lifleri referans alarak bölgesel saç adayları üret. **Kaynak:** G3. **Bağımlılık:** Sabit kafa geometrisi ve İ7 eş çekim profili. **Bitiş:** Kâkül, şakak, tepe, ense ve at kuyruğu özgün karakter silüetini geri kazanır; başarısız kart adayları ana sahneye alınmaz.

## İ5 — Kıyafet ve kumaş

- [x] **A1-İ5-01:** Mevcut tişört, şort ve bot geometrisini High gövde ölçülerine göre yeniden değerlendir; görünür cilt sızıntılarının temel nedenlerini gider. **Kaynak:** C1 + G1. **Bağımlılık:** İ1 sabit beden ve İ6 temel poz seti. **Bitiş:** Nötr pozda kıyafet ve bot yüzeyleri okunur şekilde oturur; görünür, büyük kesişmeler ortadan kaldırılır.

## İ6 — İskelet ve animasyon

- [x] **A1-İ6-01:** Native yüz ve beden sürücülerini aynı zaman tabanında birleştir; mevcut kemik kimliklerini değiştirmeden temel idle, yürüyüş, göz kırpma ve çene hareketlerini birlikte oynat. **Kaynak:** C1 + G1. **Bağımlılık:** İ1 ve İ2 sabit referansları. **Bitiş:** Ayrı animasyon sürücüleri birbirini bozmadan bağımsız High oyun sahnesinde çalışır.

## İ7 — Aydınlatma ve sahne

- [x] **A1-İ7-01:** Aşırı karanlık ve patlamış pozlamayı gider; değişmeyen kamera, poz, ışık ve çözünürlük kullanan bir referans önizleme sahnesi oluştur. **Kaynak:** G2. **Bağımlılık:** High referansı. **Bitiş:** Ön, profil, üç çeyrek, arka ve tam boy çekimlerde saç, yüz, ayak ve giysi detayları güvenle değerlendirilebilir.

## İ8 — Otomatik kalite ve birleştirme

- [ ] **A1-İ8-01:** Sekiz işçinin yalıtılmış alanlarını hazırla; 299 paketli High temelini sürümle, varlık sahipliğini ve kaynak bütçesini kaydet. Çalışan bütün adayları ayrı bir birleşik sahnede yükle. **Kaynak:** C0 + G2. **Bağımlılık:** Önce sabit referans, sonra işçi adayları. **Bitiş:** Tekrarlanabilir başlangıç, varlık bütünlüğü, bağımsız oyun açılışı ve geri alma yolu çalışır.

---

# AŞAMA 2 — AAA görsel kalitenin yükseltilmesi

**Puan hedefi:** 83–92 aralığından 90–95 aralığına ilerleme.

**Somut sonuç:** Karakter yakın çekimde yapay saç, plastik cilt, anatomik deformasyon ve düşük kaliteli materyal hissini kaybeder; bütün yüzeyler fiziksel olarak tutarlı görünür.

## İ1 — Ana gövde ve topoloji

- [x] **A2-İ1-01:** Eklem bölgelerinde geometri akışını ve ağırlıklandırmaya uygun yüzeyleri iyileştir. Anatomik hacmi koruyarak deforme olan bölgeleri düzelt; gerekiyorsa yalnız yerel quad topoloji revizyonu yap. **Kaynak:** C1 + G2. **Bağımlılık:** İ6 kemik eksenleri; İ5 giysi referansı. **Bitiş:** Omuz, dirsek, diz ve kalça hareketlerinde belirgin çökme, şişme veya yüzey yırtılması görülmez.

## İ2 — Yüz, mimik ve konuşma

- [x] **A2-İ2-01:** ARKit/FACS uyumlu yüz kontrol eşlemelerini tamamla; MetaHuman native rig ile çakışan ayrı kontrol sistemleri oluşturma. **Kaynak:** C1 + G2. **Bağımlılık:** İ6 rig sözleşmesi. **Bitiş:** Temel duygular ve asimetrik ifadeler Derin'in kimliği korunarak çalışır.

- [ ] **A2-İ2-02:** Göz kapağı, kornea, tearline, diş, dil ve ağız içi geometrisini yakın çekimlerde iyileştir. **Kaynak:** G2. **Bağımlılık:** İ3 göz ve ağız materyalleri; İ7 makro ışık. **Bitiş:** Belirgin göz ve ağız kesişmeleri giderilir; açık ve kapalı ağız anatomisi doğal görünür.

## İ3 — Cilt ve materyal

- [ ] **A2-İ3-01:** Gereksinime uygun 4K/8K kaynak PBR dokuları oluştur veya mevcut lisanslı kaynakları iyileştir. Mikro normal, gözenek, roughness, renk çeşitliliği ve SSS parametrelerini düzenle. **Kaynak:** G3–G4; ağır baking tek başına zamanlanır. **Bağımlılık:** İ1 UV; İ2 yüz yüzeyi. **Bitiş:** Yakın çekimde mikrodetaylar korunur; UV dikişleri ve yapay parlama görünmez.

- [ ] **A2-İ3-02:** Yüksek çözünürlüklü kaynaklardan hedef donanıma uygun runtime materyal ve doku profilleri üret. **Kaynak:** G2. **Bağımlılık:** İ7 render profili. **Bitiş:** Görsel kalite karşılaştırması geçilir; yüksek çözünürlüklü özgün kaynaklar kaybedilmez.

## İ4 — Saç, kaş ve kirpik

- [ ] **A2-İ4-01:** Bölgesel Groom yoğunluğu, gerçek lif geometrisi, kök-uç geçişi, anisotropic shading ve saç atlaslarını iyileştir. Kâkül, tepe ve kuyruk için ayrı strand/card stratejileri oluştur. **Kaynak:** G3. **Bağımlılık:** İ3 materyal sözleşmesi ve İ1 kafa ölçüleri. **Bitiş:** Kask görünümü, düz kart şeritleri, yapay saç çizgisi ve büyük açıklıklar giderilir.

- [ ] **A2-İ4-02:** Kaş ve kirpik liflerini yüz deformasyonuna uygun hale getir. **Kaynak:** G2. **Bağımlılık:** İ2 göz kapağı ve ifade kontrolleri. **Bitiş:** Kaşlar ve kirpikler göz kırpma ve mimik sırasında doğru yüzeyi takip eder.

## İ5 — Kıyafet ve kumaş

- [ ] **A2-İ5-01:** Kıyafet kalıplarını, giysi katmanlarını, dikişleri, kumaş normal ve roughness detaylarını iyileştir. Bot ve bilek geometrisini hareketli ayak ölçülerine uygun hale getir. **Kaynak:** C1 + G3. **Bağımlılık:** İ1 gövde adayı ve İ3 materyalleri. **Bitiş:** Giysi yakın çekimde doğal kumaş hissi verir; bot bileği ve ön ayak uyumu sağlanır.

## İ6 — İskelet ve animasyon

- [ ] **A2-İ6-01:** Tam beden IK/FK, el ve parmak kontrolleri, baş yönelimi ve yüz kontrol eşlemesini geliştir. Eklem limitlerini ve skin weight sorunlarını gider. **Kaynak:** C1 + G1. **Bağımlılık:** İ1 topoloji, İ2 yüz kontrolleri. **Bitiş:** Rig, farklı anatomik pozlara geçerken karakter ağında belirgin yıkıcı deformasyon oluşturmaz.

## İ7 — Aydınlatma ve sahne

- [ ] **A2-İ7-01:** Sıcak ve soğuk iç ışık, stüdyo, gün ışığı, düşük ışık ve sert yan ışık için ayrı sahne profilleri hazırla. Kamera perspektifi, gölgelendirme ve renk yönetimini tutarlı hale getir. **Kaynak:** G2–G3. **Bağımlılık:** İ3 ve İ4 önceki adayları. **Bitiş:** Bütün sahneler karşılaştırılabilir; görsel kusurlar ışıkla gizlenmez.

## İ8 — Otomatik kalite ve birleştirme

- [ ] **A2-İ8-01:** Görsel adayların manifest, kaynak sürümü, materyal bağımlılığı ve üretim adımlarını kaydet. Yalnız referanstan daha iyi veya eşdeğer olan adayları birleştir. **Kaynak:** C0 + G2. **Bağımlılık:** İ1–İ7 aday çıktıları. **Bitiş:** Yeni birleşik karakter önceki çalışır sürüme göre kimlik, yüz, saç veya beden gerilemesi göstermez.

---

# AŞAMA 3 — Fiziksel gerçekçilik ve etkileşimli animasyon

**Puan hedefi:** 90–95 aralığından 95–97 aralığına ilerleme.

**Somut sonuç:** Derin yalnızca kaliteli görünen bir model olmaktan çıkar. Yürür, koşar, oturur, konuşur, doğal bakış ve mimikler üretir; saç ve kıyafetleri hareketine fiziksel olarak tepki verir.

## İ1 — Ana gövde ve topoloji

- [ ] **A3-İ1-01:** Dinamik yürüyüş, koşu, oturma, dönme ve uzanma pozlarında gövde deformasyonlarını düzelt. **Kaynak:** C1 + G2. **Bağımlılık:** İ6 hareket seti; İ5 çarpışma yüzeyleri. **Bitiş:** Önceden belirlenmiş pozların dışında da anatomik hacim korunur; belirgin yüzey katlanması veya yırtılması oluşmaz.

## İ2 — Yüz, mimik ve konuşma

- [ ] **A3-İ2-01:** Türkçe fonem-viseme eşlemesini, P/B/M kapanışlarını, çene, dil ve dudak geçişlerini geliştir. İngilizce konuşma desteğini de özgün kabul matrisi gereğince koru. **Kaynak:** G2–G3. **Bağımlılık:** İ6 yüz sürücüsü; İ8 yetkili AURA bağlantısı. **Bitiş:** Yeni ve bağımsız konuşma örneklerinde doğal dudak hareketi, mimik ve doğru ses eşleşmesi elde edilir.

- [ ] **A3-İ2-02:** Canlı konuşma için ses örneği sayacına bağlı zamanlama; iptal, kesme, yeniden başlatma ve eski oturum reddini bağla. **Kaynak:** C0 + G1. **Bağımlılık:** İ8 mevcut AURA yetkilendirme sözleşmesi. **Bitiş:** Konuşması kesilen karakter yanlış oturumun dudak hareketine devam etmez.

## İ3 — Cilt ve materyal

- [ ] **A3-İ3-01:** Dinamik ifade ve eklem hareketlerine tepki veren cilt kırışıklıklarını, normal/roughness geçişlerini ve göz nemi materyallerini geliştir. **Kaynak:** G2–G3. **Bağımlılık:** İ2 yüz kontrolleri; İ6 beden ve yüz animasyonu. **Bitiş:** Kırışıklık ve cilt ışık tepkisi hareketle uyumludur; yüz nötre döndüğünde kalıcı görsel iz oluşmaz.

## İ4 — Saç, kaş ve kirpik

- [ ] **A3-İ4-01:** Özgün at kuyruğuna bağımsız dinamik hareket, kök sabitleme ve kafa, omuz, boyun çarpışmalarını uygula. Gerekirse proxy collider ve bölgesel simülasyon kullan. **Kaynak:** G3. **Bağımlılık:** İ1 beden yüzeyi; İ6 hareket seti. **Bitiş:** At kuyruğu baş hareketinin mekanik kopyası olmadan doğal salınım yapar; görünür gövde içinden geçme oluşmaz.

- [ ] **A3-İ4-02:** Saç LOD geçişlerinde şekil, yoğunluk ve dinamik davranış sürekliliğini koru. **Kaynak:** G2. **Bağımlılık:** İ7 kamera mesafeleri. **Bitiş:** Kamera yakınlaşıp uzaklaşırken belirgin saç kaybolması, geometri sıçraması veya kimlik değişimi görülmez.

## İ5 — Kıyafet ve kumaş

- [ ] **A3-İ5-01:** Kıyafet fizik parametrelerini, ağırlıklarını, hareket sınırlarını ve simülasyon çarpışmalarını oluştur. **Kaynak:** G2–G3. **Bağımlılık:** İ1 gövde; İ6 animasyon; İ4 fizik sınırları. **Bitiş:** Yürüme, koşma ve oturma sırasında kumaş doğal tepki verir; belirgin gövde kesişmesi ve fizik patlaması oluşmaz.

- [ ] **A3-İ5-02:** Bot–cilt ve bot–zemin temasını ayrı ayrı düzelt. Taban/topuk temasını, ayak parmağı deformasyonunu ve bilek bölgesini kontrol et. **Kaynak:** C1 + G2. **Bağımlılık:** İ6 ayak IK. **Bitiş:** Ayak kayması, görünür zemin penetrasyonu ve ayakkabıdan çıkan cilt ortadan kaldırılır. Zemin yüksekliği değiştirilmez.

## İ6 — İskelet ve animasyon

- [ ] **A3-İ6-01:** Yürüyüş, koşu, dönüş, oturma, uzanma ve jest geçişlerini tam beden IK/FK ile tamamla. Root motion, pelvis, diz ve ayak temaslarını birlikte ele al. **Kaynak:** C1 + G2. **Bağımlılık:** İ1 gövde ve İ5 ayakkabı. **Bitiş:** Hareket sırasında belirgin ayak kayması, eklem sıçraması veya geçiş kopması oluşmaz.

- [ ] **A3-İ6-02:** Nefes alma, doğal göz kırpma, hafif ağırlık aktarımı, göz ve baş takibi ile dinleme/düşünme/konuşma davranışlarını geliştir. **Kaynak:** C1 + G1. **Bağımlılık:** İ2 yüz sürücüsü; İ8 oturum durumu. **Bitiş:** Karakter sabit animasyon döngüsü yerine konuşma bağlamına uygun doğal davranışlar sergiler.

## İ7 — Aydınlatma ve sahne

- [ ] **A3-İ7-01:** Hareketli karakteri takip eden kamera, gerçek zamanlı ışık ve gölge profillerini iyileştir. Holografik ve şeffaf panel önünde karakterin renk, derinlik, saydamlık ve kenar bütünlüğünü değerlendir. **Kaynak:** G3. **Bağımlılık:** İ1–İ6 birleşik hareket ve materyal çıktıları. **Bitiş:** Dinamik çekimlerde yüz görünmez olmaz; holografik sahne karakter anatomisini veya materyallerini bozmaz.

## İ8 — Otomatik kalite ve birleştirme

- [ ] **A3-İ8-01:** Saç, kumaş, rig, materyal ve canlı ses girişini tek High oyun adayında birleştir. **Kaynak:** G3–G4. **Bağımlılık:** İ1–İ7 uyumlu adayları. **Bitiş:** Karakter bağımsız oyun sürecinde yürür, konuşur ve çevresel değişimlere tepki verir; ağır fizik alt sistemleri birbirini devre dışı bırakmaz.

---

# AŞAMA 4 — Gerçek zamanlı üretim, optimizasyon ve Character Factory

**Puan hedefi:** 95–97 aralığından tüm işçilerde 99/100 seviyesine ilerleme.

**Somut sonuç:** Yüksek kaliteli karakter, performans ve bellek sınırlamaları içinde kararlı çalışan, yeniden oluşturulabilen ve AURA tarafından yönetilebilen üretim adayına dönüşür.

## İ1 — Ana gövde ve topoloji

- [ ] **A4-İ1-01:** Deformasyonları koruyarak runtime mesh LOD ve UV bağımlılıklarını optimize et. **Kaynak:** C1 + G2. **Bağımlılık:** İ6 animasyon ve İ7 performans profili. **Bitiş:** Optimize gövde önceki görsel seviyeyi korur; deformasyon kaynaklı maliyet ölçülebilir biçimde azalır.

## İ2 — Yüz, mimik ve konuşma

- [ ] **A4-İ2-01:** Canlı ses, yüz animasyonu ve rig işlemlerinin zamanlama maliyetini azalt. Gereksiz GPU/CPU kopyalarını ve oturum gecikmelerini gider. **Kaynak:** G2. **Bağımlılık:** İ6 rig, İ8 AURA bağlantısı. **Bitiş:** Yüz ve konuşma sürücüsü uzun etkileşim sırasında gecikme biriktirmez; lip-sync kalitesi korunur.

## İ3 — Cilt ve materyal

- [ ] **A4-İ3-01:** Doku residency, streaming, mip zincirleri, materyal varyantları ve SSS maliyetini optimize et. Yüksek çözünürlüklü master dokuları koru. **Kaynak:** G2–G3. **Bağımlılık:** İ7 performans ölçümü. **Bitiş:** Görsel regresyon olmadan runtime bellek tüketimi ve shader maliyeti azalır.

## İ4 — Saç, kaş ve kirpik

- [ ] **A4-İ4-01:** Saç görünürlüğü, gölgeler, Groom simülasyonu ve strand/card dağılımını gerçek profiler verilerine göre optimize et. **Kaynak:** G3–G4. **Bağımlılık:** İ7 GPU profil ölçümü; İ5 fizik bütçesi. **Bitiş:** Özgün saç silüeti ve doğal fizik korunurken saçın GPU kare süresi azalır.

## İ5 — Kıyafet ve kumaş

- [ ] **A4-İ5-01:** Kumaş simülasyonu alt adımlarını, çarpışma ağı maliyetini, uzaklık temelli simülasyon LOD'larını ve kaynak paylaşımını optimize et. **Kaynak:** G2–G3. **Bağımlılık:** İ4 birleşik fizik bütçesi, İ6 animasyon. **Bitiş:** Saç ve kumaş aynı anda çalışırken görünür kalite gerilemesi, OOM veya fizik kararsızlığı oluşmaz.

## İ6 — İskelet ve animasyon

- [ ] **A4-İ6-01:** Rig değerlendirmesi, animasyon blending ve ikincil hareket maliyetlerini optimize et. Yalnız gerekli kontrolleri değerlendir; aktif konuşma ve yakın çekimlerde kaliteyi koru. **Kaynak:** C1 + G2. **Bağımlılık:** İ2 yüz ve İ7 sahne profili. **Bitiş:** Aktif animasyon maliyeti azalır; hareket sürekliliği ve doğal davranış korunur.

## İ7 — Aydınlatma ve sahne

- [ ] **A4-İ7-01:** CPU/GPU kare süresi profili çıkar; Lumen ekran probları, gölge derinliği, saç görünürlüğü, render thread ve texture streaming maliyetlerini ayrı ayrı iyileştir. **Kaynak:** G4. **Bağımlılık:** İ1–İ6 optimize adayları. **Bitiş:** Tam özellikli High karakter, A10 üzerinde 1080p/60 FPS hedefini karşılayan aday haline gelir; mevcut yerel kabul profili de ayrıca hazırlanır.

## İ8 — Otomatik kalite ve birleştirme

- [ ] **A4-İ8-01:** Creator yükleme ve tam derleme bellek sorununu gider; aşamalı derleme, kontrollü derleyici sayısı ve yeniden kullanılabilir önbellek oluştur. **Kaynak:** C1 + G4. **Bağımlılık:** Tüm sürümlü kaynaklar. **Bitiş:** Tam High üretim derlemesi OOM olmadan tamamlanır; kesinti sonrası devam ve yeniden üretim çalışır.

- [ ] **A4-İ8-02:** Derin üretim yöntemlerini AURA Character Factory yeteneklerine dönüştür. Yeni karakteri bağımsız doğal dil tarifinden oluşturabilecek geometri, materyal, saç, kıyafet, rig ve animasyon operasyonlarını birleştir. **Kaynak:** C1 + G3/G4. **Bağımlılık:** İ1–İ7 yeniden kullanılabilir üretim yordamları. **Bitiş:** Derin kopyası olmayan yeni karakter izole, sürümlü ve düzenlenebilir çıktı olarak oluşturulur; mevcut PermissionEngine ve MCP Gateway sınırları korunur.

---

# AŞAMA 5 — Nihai bağımsız üretim kabulü

**Puan hedefi:** 99/100 aday seviyesinden her işçi ve özgün 21 kategori için doğrulanmış 100/100.

Bu aşamada artık geliştirme tahminleri değil, gerçek ölçümler ve kabul kanıtları esas alınır.

Bütün nihai ölçümler High üretim karakterinde yapılacaktır. Low teşhis adayı veya yalnız Unreal Editor önizlemesi kabul kanıtı değildir.

## İ1 — Gövde ve topoloji kabulü

- [ ] **A5-İ1-01:** Nötr duruş, yürüyüş, koşu, oturma, dönüş, uzanma ve doğal jestler dahil en az 288 poz/karelik gelişim kapsamını ve bağımsız yeni hareketleri değerlendir. **Kaynak:** G2. **Bağımlılık:** Nihai İ5 ve İ6. **Kabul:** Doğal beden oranları, eklem hacimleri, el/parmak anatomisi, UV ve bütünlük sağlanır.

## İ2 — Yüz ve konuşma kabulü

- [ ] **A5-İ2-01:** Yüz kimliği, göz kapağı/kornea, tearline, ağız içi, temel ve karma ifadeleri gerçek oyun sürecinde doğrula. **Kaynak:** G2–G3. **Bağımlılık:** Nihai İ3 ve İ6. **Kabul:** Özgün yüz, göz, ağız, native rig ve ifade kabul kriterleri eksiksiz karşılanır.

- [ ] **A5-İ2-02:** Bağımsız Türkçe ve İngilizce konuşma örneklerini, fiziksel ekran–hoparlör gecikmesini ve 10 dakikalık drift testini tamamla. **Kaynak:** G2. **Bağımlılık:** Nihai İ8 canlı AURA. **Kabul:** Özgün matristeki en az %95 P/B/M kapanışı, en fazla 40 ms medyan, en fazla 80 ms P95 ve drift şartı ayrı ayrı karşılanır.

## İ3 — Cilt ve materyal kabulü

- [ ] **A5-İ3-01:** Bütün cilt, göz ve materyal yüzeylerini altı ışık koşulunda yakın çekim ve hareket sırasında değerlendir. Sinematik ve runtime profillerini karşılaştır. **Kaynak:** G3. **Bağımlılık:** Nihai İ2 ve İ7. **Kabul:** Cilt ve materyal kategorisinin özgün ölçütleri geçer; kaynak dokular korunur.

## İ4 — Saç kabulü

- [ ] **A5-İ4-01:** Özgün kâkül ve at kuyruğunu beş açı, yakın çekim ve dinamik hareket boyunca sınayarak kök, silüet, kaş, kirpik, fizik ve çarpışma kabulünü tamamla. **Kaynak:** G3. **Bağımlılık:** Nihai İ2, İ5, İ6 ve İ7. **Kabul:** Saçta görünür kart kenarı, belirgin açıklık, yapay kask görünümü veya görünür penetrasyon bulunmaz; özgün kimlik ve hareket korunur.

## İ5 — Kıyafet ve fizik kabulü

- [ ] **A5-İ5-01:** Bot–zemin, bot–cilt, giysi–beden, taban/topuk teması ve kumaş fiziğini ayrı ayrı, sonra birleşik hareketlerde doğrula. **Kaynak:** G2–G3. **Bağımlılık:** Nihai İ1 ve İ6. **Kabul:** Görünür bilek açıklığı, cilt sızıntısı, zemin penetrasyonu, ayak kayması veya kumaş patlaması oluşmaz.

## İ6 — Rig, animasyon ve davranış kabulü

- [ ] **A5-İ6-01:** Native yüz ve beden rig'i, bağımsız baş IK, IK/FK geçişleri, el/parmak hareketleri, lokomosyon ve bağlama duyarlı davranışları doğrula. **Kaynak:** G2. **Bağımlılık:** Nihai İ1, İ2, İ4 ve İ5. **Kabul:** Bütün hareketler doğal geçişlerle çalışır; göz, baş, mimik, jest ve nefes gerçek bağlama uygun tepki verir.

## İ7 — Sinematik ve performans kabulü

- [ ] **A5-İ7-01:** Özgün matrisin belirlediği sinematik referans ile eş kamera, poz, ışık ve çözünürlükte karşılaştırma yap. Holografik sahne ve şeffaf panel entegrasyonunu doğrula. **Kaynak:** G4. **Bağımlılık:** Nihai İ1–İ6. **Kabul:** Sinematik kalite ve sahne uyumu kanıtlanır.

- [ ] **A5-İ7-02:** Tam özellikli High karakterde 1080p uzun süreli performans kabulü yap. Ortalama FPS, %1 düşük FPS, P95/P99, bütçe dışı kareler, RAM/VRAM ve kararlılığı ayrı raporla. **Kaynak:** G4; başka GPU işi çalıştırılmaz. **Bağımlılık:** Nihai birleşik sahne. **Kabul:** Orijinal kararlı 60 FPS koşullarının tamamı sağlanır; zorunlu yerel donanım kabulü de ayrıca geçer.

## İ8 — Nihai entegrasyon ve üretim sistemi kabulü

- [ ] **A5-İ8-01:** Temiz ortamda tam High derlemesini yeniden üret; bağımsız açılış, asset bütünlüğü, kesinti sonrası kurtarma ve sürüm tekrar üretimini doğrula. **Kaynak:** C1 + G4. **Bağımlılık:** Nihai tüm kaynaklar. **Kabul:** Çalışan aday yalnız geliştiricinin mevcut önbelleğine bağımlı değildir.

- [ ] **A5-İ8-02:** Canlı AURA etkileşimi ve Character Factory üzerinden bağımsız yeni karakter üretimini doğrula. Özgün 1–3 dakikalık önizleme gereksinimini ayrı ölç; önizlemeyi tam AAA üretim süresiyle karıştırma. **Kaynak:** G3–G4. **Bağımlılık:** Nihai bütün işçiler. **Kabul:** Yeni karakter uçtan uca oluşturulur; yetkili işlemler çalışır, yetkisiz işlemler reddedilir.

- [ ] **A5-İ8-03:** Özgün 21 kabul kategorisinin her biri için gerçek kanıt, test yöntemi, sürüm ve sonuç kaydet. **Kaynak:** C0 + gerektiğinde G4. **Bağımlılık:** Bütün nihai kabul çıktıları. **Kabul:** 21/21 PASS ve hiçbir çözülmemiş üretim engeli bulunmaması.

---

## 6. Özgün 21 kabul kategorisi ve sorumlular

Bu liste mevcut `SonKabulMatrisi.md` içindeki kategorileri korur. Nihai kriterlerin ayrıntıları değiştirilmeden uygulanacaktır.

| No | Kabul kategorisi | Birincil sorumlu | Destek |
|---:|---|---|---|
| 01 | Yüz anatomisi ve kimlik | İ2 | İ1, İ6 |
| 02 | Cilt ve materyal | İ3 | İ7 |
| 03 | Göz | İ2 | İ3 |
| 04 | Ağız | İ2 | İ3 |
| 05 | Saç ve Groom | İ4 | İ6, İ7 |
| 06 | Kaş ve kirpik | İ4 | İ2 |
| 07 | Beden anatomisi | İ1 | İ6 |
| 08 | El ve parmak | İ1 | İ6 |
| 09 | Kıyafet ve ayakkabı | İ5 | İ1, İ6 |
| 10 | Native yüz rig'i | İ2 | İ6 |
| 11 | Beden rig'i | İ6 | İ1 |
| 12 | Yüz ifadeleri | İ2 | İ6 |
| 13 | Beden animasyonu | İ6 | İ1, İ5 |
| 14 | Türkçe konuşma | İ2 | İ8 |
| 15 | İngilizce konuşma | İ2 | İ8 |
| 16 | Doğal davranış | İ6 | İ2, İ8 |
| 17 | Sinematik render | İ7 | İ3, İ4 |
| 18 | Runtime assembly | İ8 | Tümü |
| 19 | Gerçek zamanlı performans | İ7 | Tümü |
| 20 | Canlı AURA | İ8 | İ2, İ6 |
| 21 | Yeniden kullanılabilir üretim | İ8 | Tümü |

Holografik panel desteği, Character Factory otomasyonu ve 8K kaynak dokular gibi yeni geliştirme hedefleri mevcut kategorilere katkı sağlar. Özgün kategorilerin kaldırılması ya da gevşetilmesi anlamına gelmez.

---

## 7. Kritik darboğazlar ve çözüm planı

### 7.1 Saç ve kumaş fiziğinin birlikte VRAM tüketmesi

- Ayrı fizik maliyetleri ölçülür.
- Yüksek kaliteli kaynak geometri korunur.
- Simülasyon için uygun karmaşıklıkta proxy yüzeyler kullanılır.
- Kamera mesafesine göre simülasyon LOD profilleri oluşturulur.
- GPU ağır işlerinin eş zamanlı çalışması kaynak rezervasyonuyla sınırlandırılır.
- Tam karakter performans ölçümünde bütün gerekli fizik özellikleri açık tutulur.

**Sorumlular:** İ4, İ5, İ6, İ7.

### 7.2 Creator yükleme ve tam derleme OOM sorunu

- Tekrarlanan paket yüklemeleri ve geçici kopyalar belirlenir.
- Derleme ve baking aşamalara ayrılır.
- Derleyici işçi sayısı gerçek sistem belleğine göre sınırlandırılır.
- GPU ve CPU belleği ayrı gözlenir.
- Geçerli ara çıktılar tekrar kullanılır.
- Bellek koruması aşılmadan kontrol noktası alınır.

**Sorumlu:** İ8.  
**Destek:** İ7 ve bütün asset üreticileri.

### 7.3 Dudak senkronizasyonu gecikmesi

- Ses örneği saati, animasyon saati ve render zamanı ayrı ölçülür.
- Mikser içi zamanlama ile fiziksel görüntü–hoparlör zamanlaması birbirine karıştırılmaz.
- Fonem geçişleri önceden hazırlanabilir ancak canlı ses akışı desteklenir.
- Eski oturum ve iptal edilen konuşmalar kesin şekilde ayrılır.

**Sorumlular:** İ2, İ6, İ8.

### 7.4 Görsel kalite ve performans çakışması

- Her optimizasyon, değişmeyen görsel referansa karşı değerlendirilir.
- Sinematik ve runtime varlık profilleri ayrı yönetilir.
- Gerekli görsel özellikler kapatılarak performans kabulü elde edilmez.
- Performansı artırırken saç, cilt veya kimlik kalitesini düşüren adaylar reddedilir.

**Sorumlular:** İ3, İ4, İ5, İ7, İ8.

### 7.5 Paralel işçiler arasında uyumsuzluk

- Kemik kimlikleri, koordinat sistemi, birim ölçeği, UV ve materyal arayüzleri sürümlenir.
- Bir işçi ortak sözleşmeyi tek başına değiştiremez.
- Uyumsuz çıktılar ayrı aday olarak saklanır.
- İ8 birleştirme sırasını ve gerekli yeniden üretimi yönetir.

**Sorumlular:** İ1, İ6, İ8.

---

## 8. Geliştirme ve doğrulama disiplini

### 8.1 Öncelik sırası

1. Gerçek karakter geliştirme.
2. Görsel ve etkileşimli çalışan çıktı.
3. Sonraki adıma geçmek için zorunlu küçük teknik doğrulama.
4. Uyumluluk ve regresyon kontrolü.
5. Nihai kapsamlı kabul.

İlk dört aşamada her küçük değişiklik için uzun kabul testleri tekrarlanmayacaktır. Ancak yeni varlığın çalıştığı, önceki kazanımları bozmadığı ve bütünlük şartlarını koruduğu doğrulanacaktır.

Kapsamlı ve bağımsız 100/100 kabulü son aşamada yapılacaktır.

### 8.2 Aday yükseltme kuralları

Bir adayın ana çalışma referansına alınabilmesi için:

- Çalışır durumda olması.
- Özgün Derin kimliğini koruması.
- İlgili kusuru görünür veya ölçülebilir olarak gidermesi.
- Başka bir kabul kategorisini geriletmemesi.
- Varlık kaynağının ve üretim yönteminin kayıtlı olması.
- Güvenli geri alma yolunun bulunması.

### 8.3 Engellenen görevler

- Aynı başarısız yaklaşım gereksiz yere tekrarlanmaz.
- Bir yöntem güvenilir sonuç vermediğinde alternatif teknik değerlendirilir.
- Çözümden emin olunmayan önemli mimari veya fizik sorunları proje sahibine iletilir.
- Engellenen işçi başka uygulanabilir göreve geçer.
- Bir alt sistemdeki engel diğer yedi işçinin durmasına neden olmaz.

### 8.4 Puanlama

- Tahmini mühendislik puanı ile doğrulanmış kabul puanı ayrı tutulur.
- Bir puan yalnız somut geliştirme ve mevcut kanıtla yükseltilir.
- Dosya üretilmesi, başarılı import veya derlemenin geçmesi tek başına görsel kabul değildir.
- 100/100 yalnız özgün kabul şartlarının tamamı karşılandığında atanabilir.
- Eksik veya doğrulanmamış kriterler açık kalır.

---

## 9. GitHub ve üretim güvenliği

- [ ] Her işçi için ayrı geliştirme dalı kullan.
- [ ] Yalnız işçinin sorumluluğundaki dosyaları değiştir.
- [ ] Ana dalı ve canlı üretimi koru.
- [ ] Yetkisiz main push, merge veya canlı dağıtım yapma.
- [ ] Özel sunucu IP adresi, SSH anahtarı, erişim tokeni ve altyapı sırrını depoya ekleme.
- [ ] Lisanslı varlıkların kaynaklarını ve kullanım haklarını kaydet.
- [ ] Dağıtım hakkı olmayan kaynak varlıkları açık GitHub deposuna yükleme.
- [ ] AURA entegrasyonunu mevcut CapabilityRegistry, PermissionEngine ve MCP Gateway sınırları üzerinden gerçekleştir.
- [ ] Yeni ücretli kaynak ve altyapı değişikliğini açık sahip onayı olmadan oluşturma.

---

## 10. İlerleme raporu

Her işçi yalnız anlamlı bir geliştirme, yeni ölçüm veya engel oluştuğunda kısa rapor verir.

| Alan | Kaydedilecek bilgi |
|---|---|
| İşçi | İ1–İ8 |
| Görev | Benzersiz görev kimliği |
| Durum | READY / IN_PROGRESS / BLOCKED / CANDIDATE_READY / INTEGRATED / ACCEPTED |
| Önceki puan | Son kayıtlı tahmin veya doğrulanmış değer |
| Güncel puan | Kanıtla desteklenen değer |
| Sonuç | Görsel ve teknik olarak ne değişti? |
| Kaynak | Tepe VRAM, RAM, süre |
| Kanıt | Tekrar üretilebilir varlık veya ölçüm kaydı |
| Sıradaki iş | Beklemeden başlanabilecek görev |

İ8 ayrıca bütün işçilerin toplam kaynak tüketimini, bekleme süresini ve birleşik adayın kabul durumunu takip eder.

**Ana ilerleme göstergesi: 21 bağımsız kabul kategorisinin tamamlanma durumu.**

---

## 11. Nihai teslimat

- [ ] 100/100 kaliteyi sağlayan Derin sinematik karakteri.
- [ ] 100/100 kabulü sağlayan gerçek zamanlı Derin karakteri.
- [ ] Native yüz ve beden rig'i.
- [ ] Doğal konuşma, yüz ifadeleri ve ikincil hareketler.
- [ ] Gerçek zamanlı saç ve kumaş fiziği.
- [ ] Optimum runtime materyal ve LOD profilleri.
- [ ] Başarılı tam üretim derlemesi.
- [ ] Canlı AURA entegrasyonu.
- [ ] Bağımsız yeni karakter oluşturabilen AURA Character Factory.
- [ ] Tekrar üretilebilir kaynak ve üretim prosedürleri.
- [ ] 21/21 bağımsız PASS ve eksiksiz kabul kanıtları.

**Proje, yalnız başarılı bir render veya yüksek ortalama FPS elde edildiğinde tamamlanmış sayılmaz. Derin'in bütün görsel, fiziksel, etkileşimli ve üretim gereksinimleri doğrulandığında tamamlanır.**
