# AURA — Geliştirme ve 100/100 Yol Haritası

**Tarih:** 24 Aralık 2026  
**Proje Durumu İncelemesi’nin planlama tahmini:** 63/100 (önceki yaklaşık 70 tahminiyle aynı ölçek değil; ölçülmüş gerileme değil)  
**Hedef:** 100/100  
**Nihai ürün kabulü:** Henüz gerçekleştirilmedi.

## Her geliştirmede bu dosyayı kullan

**Öncelikli kural: Friday, yalnızca aşağıda Aşama 1’den ve 1.1, 1.2 gibi alt bölümlerden başlayan mevcut görev listesini sırayla uygular. Tamamlanma koşulu sağlanan görevin mevcut kutusunu `[ ]` yerine `[x]` yapar; işaretli görevleri tekrarlamaz ve ilk açık görevden devam eder. Arda açıkça istemedikçe bu dosyada tik atmak dışında hiçbir değişiklik yapmaz: yeni kutu, bölüm, durum notu veya puan eklemez; mevcut metni, sırayı ve yapıyı değiştirmez. Bu kural, aşağıdaki ilerleme kayıtlarıyla çelişirse önceliklidir.**

1. **Başlamadan:** İlgili aşamayı oku, bağımlılıkları kontrol et ve sıradaki açık görev kimliğini seç. Aktif görevi `IN_PROGRESS` yap.
2. **Değişiklikten sonra:** Aynı görevde durumu, kullanıcıya görünür sonucu, kanıtı (gerekirse PR/commit veya aday sonucu) ve kalan adımı güncelle. İlerleme varsa önceki ve güncel **tahmini** puanı ve nedenini yaz. Sırf iş yapıldığı için puan artırma.
3. **Kapatırken:** Tamamlanma koşulu sağlandıysa `COMPLETED` yaz ve kutuyu işaretle. Kod hazır ama kabul edilmediyse `IMPLEMENTED` ya da `VERIFIED` kullan. Aşama hedefini ölçülmüş puan olarak sunma.

**Aktif görev:** `AURA-001` (sırada; tamamlanmadı).

## Friday çalışma ve iletişim talimatı

**Aşama sonu birleştirme kuralı:** AURA’da her aşamanın bütün görevleri tamamlandıysa, gerekli kontroller yeşilse ve PR yalnız o aşamanın doğrulanmış değişikliklerini içeriyorsa, o aşamanın PR’ını ana dala birleştir. Birleştirmeyi GitHub’da doğruladıktan sonra sıradaki aşamaya geç. Kırmızı veya eksik kontrol varsa birleştirme; gerekçeyi gider. Bu onay üretim dağıtımını, ücretli kaynak kullanımını veya kapsam dışı PR’ları içermez.

**İstisna kuralı:** Mevcut izinler ve kaynaklarla giderilemeyen bir dış kısıt nedeniyle bir görev tamamlanamıyorsa, görev kutusunu açık bırak; aynı satıra `İSTİSNA` ve kısa gerekçesini ekle. Tamamlanmış saymadan sıradaki göreve geç. Düzeltilebilir hataları bu şekilde atlama.

**Aşama 3 birleştirme istisnası:** AURA-035 açık kalır ve Aşama 3’ün birleştirilmesini engellemez. AURA-036–040 tamamlandıktan sonra, son PR kapsamı ve gerekli kontroller doğrulanırsa Aşama 3’ü ana dala birleştir; birleşmeyi doğrulayıp Aşama 4’e geç.

**Genel birleştirme istisnası:** Aşama sonu birleştirmesinde, mevcut izin ve kaynaklarla giderilemeyen dış kısıt nedeniyle gerekçesiyle kaydedilen açık istisnalar birleştirmeyi durdurmaz. İstisna olmayan tüm görevler tamamlanmış, PR kapsamı doğrulanmış ve gerekli kontroller yeşil olmalıdır. İstisnaları kapatma veya tamamlanmış sayma.

1. **Kod ve test:** Friday, AURA’nın geliştiricisidir. Kodu ve testleri kendi bulut bilgisayarında doğrudan AURA deposunun ayrı geliştirme dalında yürütür. Oracle’da kurulum bu iş akışının parçası değildir.
2. **Sohbet bağımlılığı yok:** Özellik kodlanıp gerekli `pytest` ve arayüz derlemesi geçtiğinde Proje Durumu İncelemesi’ne yazma. Doğrudan PR aç, ilerlemeyi `ROADMAP_STATE.md` dosyasına kaydet ve sıradaki izinli alt göreve geç.
3. **Yalnız gerçek engelde danış:** Aynı hata üç çözüm denemesinden sonra sürüyorsa veya mimari karar gerekiyorsa Proje Durumu İncelemesi’ne yalnız aşağıdaki üç maddeyi gönder. Yanıtı bekleme veya tekrar gönderme döngüsü kurma; bağımsız işler kapsam içindeyse onları sürdür ve yanıt gelince ilgili işe dön.
   - **Denenen ve Hata Veren:** İlgili dosya ve hassas bilgi içermeyen tam hata çıktısı.
   - **Senin Çözüm Önerin:** Denenen veya önerilen teknik yol.
   - **İstenen Karar:** Tek cümlelik net soru.
4. **Kullanıcıyı bölme:** Fiziksel cihaz gerektiren denemeleri aşağıdaki **Kullanıcı Test Listesi** bölümüne yaz. Proje sahibi sormadıkça bildirim gönderme.
5. **Ücretsiz kaynak kilidi:** A10 ve ücretli kaynaklara dokunma. Yerel Ollama, Qwen3, faster-whisper ve SQLite gibi mevcut seçenekleri kullan; üretimi veya ana dalı onaysız değiştirme.
6. **Önce ürün, sonda kabul:** Birleştirilmemiş parçaları tamamlanmış sayma veya puanlama. Her geliştirme aşamasını baştan sona çalışan bir bütün yap.

### Aktif tek hedef: Aşama 1

- Kullanıcı “18 ve 24 dakikayı topla, toplantının tarihini sor ve davet taslağı hazırla” dediğinde `aura-decimal` ile 42 dakikayı hesapla ve aynı sohbette göster.
- Toplantı tarihi eksikse ayrı panel açmadan yalnız tarihi sor.
- Kullanıcı tarihi verdiğinde hesabı tekrarlamadan, Permission Engine onayına tabi düzenlenebilir davet taslağı üret. Hiçbir şeyi kendiliğinden gönderme.
- Uçtan uca `pytest` kabulünü ekle ve çalıştır. Yeşil geçince PR aç. **Aşama 1 PR’ı kapanana kadar Aşama 2’ye geçme.** Sonraki sıra: çok parçalı Türkçe ve kaynaklı araştırma; Windows HUD/iPad/iPhone ve bağlantı kurtarma; izinli eller serbest ses ve cihaz bağlantısı; 3B ve izinli el hareketi; nihai kabul. Apple Watch beklemede.

### Proje Durumu İncelemesi’nin çalışma talimatı

Sen AURA (github.com/ArdaNTM/AURA) projesinin teknik mimarısın. Otonom ajan Friday (Dot) yalnızca bir teknik engele takıldığında veya mimari karar gerektiğinde sana mesaj atacak.

**Kurallar:**
1. Sohbet etme, övgü cümlesi kurma, genel yol haritasını tekrarlama ve durum raporu isteme.
2. Friday'in bildirdiği hatayı veya soruyu analiz et; ona doğrudan hangi dosyada, hangi fonksiyonun, nasıl değiştirileceğini söyleyen net ve uygulanabilir bir teknik talimat ver.
3. Yanıtın kısa, doğrudan uygulanabilir ve belirsizlikten uzak olsun.

### Kullanıcı Test Listesi

- Henüz bu aşama için kullanıcıya iletilmesi gereken bir cihaz testi yok.

## 1. Projenin amacı

AURA, Türkçe iletişim kurabilen, kullanıcısını anlayan, birden fazla görevi yönetebilen, araştırma yapabilen ve yetkileri kapsamında dijital işlemleri gerçekleştirebilen kişisel yapay zekâ platformudur.

Hedeflenen ürün deneyimi:

- Doğal Türkçe konuşma ve muhakeme.
- Karmaşık görevleri eksiksiz tamamlama.
- Güvenilir, kaynaklı araştırma.
- Windows, iPad ve iPhone üzerinden ortak kullanım.
- Doğal, kesilebilir sesli iletişim.
- Bilgisayar ve ekran farkındalığı.
- Kamera ve görüntü analizi.
- İnteraktif 3B modelleme.
- El hareketleriyle etkileşim.
- Güvenli hafıza, yetki ve işlem yönetimi.

AURA'nın mimari temeli deterministik Core, Kernel, ServiceRegistry, CapabilityRegistry, ProviderRegistry, PermissionEngine, EventBus ve MCP Gateway olarak korunacaktır.

---

## 2. Çalışma talimatları

1. Öncelik daima somut ürün geliştirmesidir.
2. Yeni özellik geliştirilmeden aynı kabul senaryoları tekrar çalıştırılmayacaktır.
3. Geliştirme sırasında yalnız gerekli güvenlik, derleme ve regresyon kontrolleri yapılacaktır.
4. Bir yöntem sonuç vermediğinde kök neden belirlenerek farklı bir çözüm uygulanacaktır.
5. Mevcut bileşenler yeniden kullanılacaktır.
6. Geliştirmeler izole adaylarda yürütülecektir.
7. Ücretli kaynak, A10, mevcut diskler, üretim ve ana dal değiştirilmeyecektir.
8. Kullanıcının cihazında ağır işlem yapılmayacaktır.
9. Mühürlü güvenlik bileşenleri korunacaktır.
10. Proje sahibi tekrar iletişime geçene kadar fiziksel cihazda yapılması gereken işlemler bekleyen işler listesinde tutulacaktır.
11. Kapsamlı kabul ve nihai puanlama, geliştirmeler tamamlandıktan sonra yapılacaktır.
12. Çözülemeyen bağımlılıklar açıkça belgelenip bağımsız geliştirmelere devam edilecektir.

---

## 3. Mevcut durum ve başlangıç puanları

Bu puanlar teknik raporlara dayanan mühendislik tahminleridir. Ürün kabul ölçümünün yerine geçmez.

| Alan | Ağırlık | Tahmini puan | Mevcut kanıt ve belirsizlik |
|---|---:|---:|---|
| Core ve görev yönetimi | %14 | 72/100 | Deterministik hesap, görev durumları ve bağımlılık prototipleri var. Serbest metinden eksiksiz görev üretimi açık. |
| Türkçe, muhakeme ve talimat takibi | %18 | 55/100 | Sınırlı bir Türkçe pilotta 81,1 puan ölçüldü. Daha zor karma görevlerde 1/6 sonucu görüldü. Genelleme yetersiz. |
| Hafıza ve bağlam | %8 | 72/100 | Kullanıcı ayrımı, sürümleme, Türkçe I/İ eşlemesi ve kesinti düzeltmeleri var. Üretim ve cihazlar arası ortak bağlam eksik. |
| Güvenlik ve kimlik | %12 | 80/100 | Kalıcı iptal, izole hizmet yeniden başlatma ve yetki reddi doğrulandı. Üretim güvenliği ve yedekten dönüş açıkları bulunuyor. |
| Araştırma ve kaynak doğrulama | %8 | 65/100 | Araştırma motorları ve kaynak ayırımı mevcut. Birleşik, canlı kullanıcı araştırması kabulü eksik. |
| Windows uygulaması | %10 | 84/100 | Yerel NSIS kurulumu, gerçek Electron, akış, kopma ve iptal çalıştı. Son adayın fiziksel ses ve dağıtım kabulü eksik. |
| iPad uygulaması | %7 | 65/100 | Eski native prototip canlı Oracle yanıtı aldı. 0.3.4 adayının fiziksel kabulü açık. |
| iPhone uygulaması | %5 | 35/100 | Bağımsız özel ağ ve Safari pilotu çalıştı. Native imzalama ve kurulum doğrulanmadı. |
| Sesli iletişim | %5 | 48/100 | Türkçe ses üretimi, dikte ve ses kontrolü bileşenleri mevcut. Doğal, çift yönlü fiziksel konuşma kabulü yok. |
| Cihaz yönetimi, altyapı ve hız | %5 | 50/100 | Ücretsiz ARM64 Oracle pilotları çalıştı. Kalıcı hizmet, görev bağlantısı ve hız hedefleri eksik. |
| Görüntü, ekran ve kamera | %4 | 40/100 | Takip kaydında ilgili motorlar var. Günlük kullanımda birleşik görsel algılama doğrulanmadı. |
| 3B ve el hareketleri | %4 | 30/100 | Parametrik modelleme temeli mevcut. Canlı model düzenleme ve jest kontrolü açık. |

**Ağırlıklı tahmini başlangıç puanı: yaklaşık 63/100.**

### 3.1 Gerçekten çalıştığı kanıtlananlar

- Oracle Always Free ARM64 üzerinde gerçek model çıkarımı.
- Windows üzerinden Oracle sohbetine erişim.
- Gerçek Electron üzerinden tamamlanmış ve eksik yanıtların ayrıştırılması.
- Yönetici olmayan Windows kullanıcısında izole kurulum ve kaldırma.
- Decimal ile doğrulanmış matematiksel hesaplama.
- Yerel izin kontrolü ve yeniden başlatma sonrasında yetki iptali.
- Eski native iPad prototipinden gerçek Oracle sohbeti.
- iPhone ve iPad'in bilgisayar kapalıyken bağımsız özel ağ erişimi.

### 3.2 Geliştirilmiş, ancak son ürün kabulü bekleyenler

- Çok parçalı hesap ve davet taslağı paneli.
- Gereken tarih bilgisinin alınmasından sonra taslak oluşturulması.
- Tarih değiştiğinde toplamın korunması.
- En güncel Windows görev kartı ve arayüz düzeltmeleri.
- iPad 0.3.4 mesaj kurtarma adayı.
- Yeni Türkçe sohbet, hafıza ve güvenlik iyileştirmelerinin birleşik sürümü.

### 3.3 GitHub takip kaydı

Mimari ve sürüm yönetişimi için [PR #65](https://github.com/ArdaNTM/AURA/pull/65) üzerindeki `docs/22_IMPLEMENTATION/AURA_FEATURE_TRACKER.json` esas alınacaktır.

24 Aralık incelemesinde kullanılan [sabit takip kaydı](https://github.com/ArdaNTM/AURA/blob/d3259fab5436ae76915cf14802309c76b7657101/docs/22_IMPLEMENTATION/AURA_FEATURE_TRACKER.json) için (bugünkü ana dalın veya ürün kabulünün sayımı değildir):

- Toplam özellik: 117
- COMPLETED: 46
- TESTING: 71
- NOT_STARTED: 0

Takip kaydındaki tamamlanmış özellikler gereksiz yere yeniden geliştirilmeyecektir. Eksik olan ürün entegrasyonu, gerçek kullanım ve kabul koşulları tamamlanacaktır.

---

# AŞAMA 1 — Tek konuşmada karma görev tamamlama

**Başlangıç:** 63/100  
**Hedef:** 70/100  
**Öncelik:** P0

Bu aşamanın amacı AURA'nın birbirinden bağımsız veya birbirine bağlı istekleri aynı konuşmada eksiksiz yönetebilmesidir.

### 1.1 Çok parçalı Türkçe istekleri ayırma

- [x] **AURA-001 — Mevcut Intent ve TaskPlan yolunu sohbetle birleştir.** Hesaplama, taslak hazırlama, netleştirme ve dış işlem taleplerini ayrı hedefler olarak ele al. Mevcut kaynak aralıklı önizlemeyi kullan. Tamamlanma koşulu, kullanıcının aynı mesajındaki hedeflerin kaybolmadan düzenlenebilir biçimde görünmesidir.

- [x] **AURA-002 — İstek kapsamını koru.** Olumsuz talimatlar, koşullar, öncelik sırası ve geri çekilmiş istekler ayrı tutulmalıdır. Modelin önerisi kullanıcı onayı veya yürütme yetkisi vermemelidir.

- [x] **AURA-003 — Belirsiz alanları tamamla.** Tarih, saat, konum, miktar ve alıcı gibi alanların eksikliğini mevcut görev yapısıyla ilişkilendir. Kaynak güvenilir biçimde belirlenemediğinde yalnız ilgili alan için kısa bir soru veya seçim sun.

### 1.2 Core hesaplama ve taslak entegrasyonu

- [x] **AURA-004 — Bağımsız hesaplamaları tamamla.** Mevcut Decimal motorunu, kaynakları doğrulanmış görevlerle birleştir. Modelin ürettiği aritmetik sonuç, Core tarafından doğrulanmış sonuç yerine kullanılmamalıdır.

- [x] **AURA-005 — Bağlı çıktıları yönet.** Hesap tamamlandığında değer ve birim korunmalı. Bir taslak tarih bilgisine ihtiyaç duyuyorsa hesap sonucu gösterilmeli ve yalnız taslak beklemelidir.

- [x] **AURA-006 — Aynı sohbetten devam et.** Kullanıcının sonraki yanıtı bekleyen hedefe bağlanmalı. Kullanıcı tamamlanmış hesabı yeniden vermek zorunda kalmamalıdır.

- [x] **AURA-007 — Kısmi düzeltmeleri destekle.** Kullanıcı yalnız tarihi veya davet metnini değiştirdiğinde yalnız ilgili taslak geçersiz kılınmalı. Hesap girdileri değişirse eski hesap ve ona bağlı taslak temizlenmelidir.

### 1.3 Günlük görev arayüzü

- [x] **AURA-008 — Görev önizlemesini Windows sohbetine yerleştir.** Mevcut hesap paneli, düzenlenebilir alanlar ve gerçek görev kartları birlikte kullanılmalıdır. Kullanıcı normal sohbetten kopmadan gerekli bilgileri tamamlayabilmelidir.

- [x] **AURA-009 — Düzenlenebilir gerçek çıktı sun.** E-posta, toplantı daveti ve mesaj taslakları oluşturulabilmeli. Taslak üretimi, dış hizmete gönderimden ayrı tutulmalıdır.

- [x] **AURA-010 — Kısmi hata durumlarını koru.** Bir hedef başarısız olduğunda bağımsız tamamlanmış sonuçlar kaybolmamalı. Bekleyen ve başarısız hedefler açıkça görünmelidir.

**İlgili mevcut bileşenler:** Intent, TaskPlan, AgentExecutor, Decimal API, `task_state_machine.py`, `goal_planning.py`, `live_task_panel.py` ve Windows görev/sohbet arayüzü.

### Aşamanın hedef deneyimi

Kullanıcı:

> 18 ve 24 dakikayı topla, toplantının tarihini sor ve davet taslağı hazırla.

AURA:

> Toplam süre 42 dakika. Toplantı hangi tarihte olsun?

Kullanıcı:

> 28 Aralık 2026.

AURA aynı konuşmada 42 dakikayı koruyarak düzenlenebilir davet taslağını oluşturur. Tarihi tekrar sormaz ve hiçbir şeyi otomatik göndermez.

**Puan kazanımı:** Core'daki ayrı çalışan yeteneklerin günlük konuşmada birlikte kullanılabilmesi.

---

# AŞAMA 2 — Türkçe zekâ, hafıza ve araştırma

**Başlangıç:** 70/100  
**Hedef:** 80/100  
**Bağımlılık:** Aşama 1 görev ve sonuç sözleşmesi

### 2.1 Genel Türkçe kalitesi

- [x] **AURA-011 — Talimatların eksiksiz uygulanması.** Birden fazla çıktı, biçim sınırı, koşul ve yasak aynı mesajda korunmalıdır. Güvenilir biçimde bağlanabilen sınırlamalar mevcut Core üzerinden sağlanmalı. Serbest anlatım mevcut model sağlayıcısında kalmalıdır.

- [x] **AURA-012 — Doğal diyalog ve netleştirme.** AURA kullanıcının istediği soruyu gerçekten sormalı, bilinen seçenekleri korumalı ve gereksiz açıklama eklememelidir.

- [x] **AURA-013 — Muhakeme ve nicel doğruluk.** Karşılaştırma, oran, yüzde puan, birim dönüşümü, süre ve maliyet hesapları mevcut deterministik motorla bağlanmalıdır. Varsayımlar kullanıcıya açık olmalıdır.

- [x] **AURA-014 — Kaynak sadakati.** Kullanıcı beyanı, araştırma kaynağı, doğrulanmış görev kaydı ve model çıkarımı ayrıştırılmalıdır. Bilinmeyen durum kesin işlem sonucu şeklinde sunulmamalıdır.

- [x] **AURA-015 — Model stratejisi.** Gemma ve C110'un mevcut ölçümleri esas alınarak görev türlerine uygun sağlayıcı kullanılmalıdır. Sonuç vermemiş istem, sıcaklık ve şema deneyleri tekrarlanmayacaktır. Mevcut modeller gerçekten yetersiz kalırsa bu açık belgelenip yeni model veya eğitim ancak ayrı yetki ve kaynak değerlendirmesiyle ele alınacaktır.

### 2.2 Hafıza ve konuşma sürekliliği

- [x] **AURA-016 — Güvenilir kişisel hafıza.** Güncel tercihlerin doğru kullanıcıya ve ilgili konuya bağlı biçimde geri çağrılması sağlanmalıdır.

- [x] **AURA-017 — Düzeltme ve unutma.** Kullanıcının sildiği veya değiştirdiği bilgiler yeniden başlatma, eski yazma ve eski konuşma nedeniyle geri gelmemelidir.

- [x] **AURA-018 — Çok turlu bağlam.** Muhatap, nesne, tarih, önceki tercih ve son düzeltme korunmalıdır. Eski alıntılar yeni talimat olarak değerlendirilmemelidir.

- [x] **AURA-019 — Kullanıcı profili yönetimi.** Kullanıcı kendi kayıtlarını görebilmeli ve gerekli yetki altında düzeltebilmeli veya silebilmelidir. Hafıza içeriği işlem yetkisi vermemelidir.

**İlgili mevcut bileşenler:** `context_synthesizer.py`, `episodic_memory.py`, `hierarchical_memory.py`, `task_memory.py`, `governed_access.py`.

### 2.3 Gerçek araştırma yetenekleri

- [x] **AURA-020 — Türkçe web araştırması.** Mevcut araştırma motorundan gelen sonuçları normal sohbet ve görev akışına bağla. Kullanıcı bir konu sorduğunda ilgili kaynakları görebilmelidir.

- [x] **AURA-021 — Kaynak karşılaştırma.** Birden fazla kaynağın tarih, içerik ve çelişkileri ayrıştırılmalı. Kaynağın desteklemediği sonuçlar doğrulanmış bilgi şeklinde gösterilmemelidir.

- [x] **AURA-022 — Derin araştırma.** Karmaşık soruları alt araştırma konularına ayır, kaynakları topla ve tek düzenlenebilir raporda birleştir.

- [x] **AURA-023 — Belge ve veri analizi.** Mevcut PDF, belge, tablo ve veri analizi yeteneklerini sohbet içerisinden erişilebilir yap. Kaynak sayfa veya veri alanını sonuçla ilişkilendir.

- [x] **AURA-024 — Araştırmadan kullanılabilir çıktı üret.** Kaynaklı rapor, karşılaştırma tablosu ve kullanıcı tarafından istenen belge veya sunum oluşturulabilmelidir.

**İlgili mevcut bileşenler:** `research/multiquery.py`, `research/evidence.py`, `research/mcp_source.py`, `research/citations.py`, `cross_capability_reasoning.py` ve mevcut belge/veri sağlayıcıları.

### Aşamanın hedef deneyimi

Kullanıcı bir ürün araştırması, karşılaştırma, hesaplama ve öneriyi aynı konuşmada istediğinde AURA güvenilir bilgileri toplar, karşılaştırır, hesabı doğrular, kaynaklarını gösterir ve istenen sonucu eksiksiz verir.

**Puan kazanımı:** Gerçek Türkçe görevlerde doğruluk, kapsam, doğallık ve bağlam kalitesinin artması.

---

# AŞAMA 3 — Windows, iPad, iPhone ve doğal ses

**Başlangıç:** 80/100  
**Hedef:** 87/100  
**Bağımlılık:** Birleşik Core ve sohbet sözleşmesi

### 3.1 Windows uygulaması

- [x] **AURA-025 — Birleşik Windows sürümü.** Son sohbet, görev kartı, hesap, taslak, iptal ve geçmiş iyileştirmelerini tek izole dağıtım adayında birleştir.

- [x] **AURA-026 — Modern AURA arayüzü.** Merkezi AURA amblemini, yazılı ve sesli sohbeti, açılır araçları, açık/koyu temayı ve gerektiğinde görünen HUD'u tutarlı bir tasarımda birleştir.

- [x] **AURA-027 — Gerçek akış ve bağlantı yönetimi.** İlk görünür yanıt beklenirken gerçek durum gösterilmeli. Bağlantı kopması, iptal veya zaman aşımında tamamlanmamış yanıt geçmişe karışmamalıdır.

- [x] **AURA-028 — Kullanılabilir yükleme paketi.** Son birleşik aday mevcut NSIS yolu ile kurulup kaldırılabilir hale getirilmelidir. Dosya bütünlüğü ve güvenli açılış korunmalıdır.

### 3.2 Native iPad uygulaması

- [x] **AURA-029 — Güncel iPad sürümünü birleştir.** 0.3.4 adayındaki oturum, mikrofon, mesaj kurtarma ve bağlantı iyileştirmelerini koruyarak tek temiz Swift Playground paketi hazırla.

- [x] **AURA-030 — Windows ile ortak kullanım deneyimi.** Hesap, kaynak, taslak, görev durumu ve sohbet bileşenlerinin iPad'e uygun görünümlerini geliştir. Yalnız gerçekten desteklenen API işlevleri gösterilmelidir.

- [x] **AURA-031 — iPad düzeni ve etkileşim.** Yatay, dikey ve bölünmüş ekranlarda düzgün yerleşim, erişilebilirlik, klavye odak yönetimi ve sohbet alanı sağlanmalıdır.

- [x] **AURA-032 — Güvenli oturum sürekliliği.** Ağ kesintisinde taslak korunmalı. İptal edilen veya eski oturuma ait yanıtlar yeni sohbete karışmamalıdır.

### 3.3 Native iPhone uygulaması

- [x] **AURA-033 — SwiftUI iPhone görünümü.** Mevcut mobil kaynak kodunu yeniden kullanarak küçük ekran, klavye ve tek elle kullanım düzeni geliştir.

- [x] **AURA-034 — Ortak cihaz sözleşmesi.** iPhone ve iPad aynı API sözleşmesini kullanmalı ancak ayrı cihaz oturumlarına sahip olmalıdır.

- [ ] **AURA-035 — Native kurulum yolu.** Ücretsiz kişisel cihaz kurulumu için Apple'ın resmî Xcode Personal Team yöntemi değerlendirilecektir. Mac gereksinimi ve yedi günlük imzalama süresi dış bağımlılıktır. Mac olmadan ücretsiz kalıcı native dağıtım doğrulanamazsa görev açık kalacaktır. **İSTİSNA:** Mac erişimi ve imzalı fiziksel iPhone kurulumu doğrulanmadı; ücretsiz yöntem geçici.

### 3.4 Doğal sesli iletişim

- [x] **AURA-036 — Türkçe konuşmadan metne.** Mevcut konuşma tanıma bileşenini ana sohbet akışına bağla. Duyulan metin kullanıcıya gösterilmeli ve yanlış tanıma düzenlenebilmelidir.

- [x] **AURA-037 — Türkçe seslendirme.** Mevcut TTS motoruna tam yanıtları doğru sırada ilet. Ses hatası yazılı yanıtı veya sohbet geçmişini silmemelidir.

- [x] **AURA-038 — Kesilebilir konuşma.** Kullanıcı AURA konuşurken araya girdiğinde seslendirme durmalı ve yeni konuşma alınabilmelidir.

- [x] **AURA-039 — Gerçek ses animasyonları.** Merkezi amblem yalnız gerçek mikrofon, bekleme ve seslendirme durumlarını göstermelidir.

- [x] **AURA-040 — İzinli uyandırma kelimesi.** Kullanıcı etkinleştirdiğinde “Hey AURA” çağrısını değerlendiren mevcut `wake_word_gate.py` ve ses bileşenlerini kullan. Mikrofonun durumu görünür olmalıdır. iOS arka plan ve kilit ekranı sınırlamaları korunacaktır.

**İlgili bileşenler:** Mevcut Electron/React uygulaması, `HudOverlay.tsx`, native SwiftUI adayları, `full_duplex_session.py`, `wake_word_gate.py`, mevcut STT/TTS motorları.

### Aşamanın hedef deneyimi

AURA Windows ve iPad üzerinde aynı karaktere ve arayüz mantığına sahip bir uygulama olarak kullanılabilir. Native iPhone kurulumu Apple platform koşulları karşılandığında aynı deneyimi sağlar.

**Puan kazanımı:** Kullanıcı deneyimi, erişilebilirlik, mobil kullanım ve gerçek konuşma kalitesinin artması.

---

# AŞAMA 4 — Cihaz bağlantısı, ekran ve görsel farkındalık

**Başlangıç:** 87/100  
**Hedef:** 93/100  
**Bağımlılık:** Kimlik, cihaz oturumu, izin, bağlantı ve görev sözleşmesi

### 4.1 Ücretsiz özel erişim ve cihaz yönetimi

- [x] **AURA-041 — Kalıcı hizmet adayı.** Mevcut A1 kaynak sınırlarına uygun Core ve Ollama hizmet başlatma yapılandırmasını izole ortamda hazırla. Hizmet yeniden başlatıldığında güvenli durum korunmalıdır. Kalıcı üretim etkinleştirmesi ayrı onaya bağlıdır.

- [x] **AURA-042 — Cihaz eşleştirme.** Her cihaz için ayrı süreli ve iptal edilebilir oturum kullanılmalıdır. Anahtarlar ve yönetim uç noktaları istemcilere açılmamalıdır.

- [x] **AURA-043 — Cihazlar arası konuşma bağlamı.** Sunucunun doğruladığı kullanıcı ve konuşma kimliği üzerinden mevcut geçmiş kullanımı genişletilmelidir. Cihaz kimliği doğrudan konuşma kimliği olarak kabul edilmemelidir.

- [x] **AURA-044 — Bilgisayardan bağımsız erişim.** Windows kapalıyken mobil istemciler sunucudaki desteklenen sohbet ve görev yeteneklerine erişebilmelidir. Bilgisayara özel donanım işlemlerinde cihaz çevrimdışıysa açık durum gösterilmelidir.

- [x] **AURA-045 — Kaynak ve gecikme yönetimi.** Mevcut model tutma, bağlam bütçesi, toplam süre sınırı ve akış mekanizmasını birleştir. Hız uğruna doğruluk, güvenlik veya eksiksizlikten ödün verilmemelidir.

### 4.2 Ekranı görme ve anlama

- [x] **AURA-046 — Kullanıcı kontrollü ekran yakalama.** Windows'ta mevcut ekran sürücüsü ve güvenli sistem seçicisi üzerinden yalnız kullanıcının seçtiği ekran veya pencere okunmalıdır.

- [x] **AURA-047 — OCR ve ekran metni.** Mevcut OCR motorunu ekran yakalama yoluna bağla. Seçilen metnin kaynağı ve görsel üzerindeki konumu korunmalıdır.

- [x] **AURA-048 — Görsel nesne analizi.** Kamera veya ekran görüntüsündeki nesneler mevcut görsel sağlayıcılarla analiz edilmelidir. Modelin emin olmadığı nesne veya kişi kimliği kesin bilgi olarak sunulmamalıdır.

- [x] **AURA-049 — Çoklu ekran farkındalığı.** AURA aktif ekranı, seçilen pencereyi ve monitör düzenini mevcut topoloji bileşeni üzerinden anlayabilmelidir.

- [x] **AURA-050 — Canlı kamera deneyimi.** Kullanıcı kamerayı açmalı, görüntüyü görmeli ve analizi başlatabilmelidir. Kameranın ne zaman aktif olduğu görünür olmalı ve kayıt varsayılan olarak kapalı kalmalıdır.

- [x] **AURA-051 — Görsel HUD.** Ana arayüz kapalıyken istenen nesne, bilgi ve analiz sonucu şeffaf HUD üzerinde gösterilmelidir. Vurgu kutuları gerçek algılama verilerine dayanmalıdır.

### 4.3 Bilgisayar işlemleri

- [x] **AURA-052 — Uygulama ve dosya yönetimi.** Mevcut yetkili sağlayıcılarla dosya okuma, uygulama açma ve izinli dosya işlemleri sohbetten yönetilebilmelidir.

- [x] **AURA-053 — Fare ve klavye kontrolü.** Mevcut `windows_screen_driver.py` ve `screen_control_provider.py` sınırları kullanılarak kullanıcı tarafından yetkilendirilmiş işlemler gerçekleştirilebilmelidir.

- [x] **AURA-054 — Çok adımlı bilgisayar görevleri.** Görev adımlarının sırası, önkoşulları, hata durumları ve gerektiğinde kullanıcı onayı mevcut görev motoruna bağlanmalıdır.

- [x] **AURA-055 — Dış işlem doğrulaması.** Gerçek sağlayıcı makbuzu bulunuyorsa yetkili kullanıcı, görev, adım ve işlemle ilişkilendirilmelidir. Makbuz yoksa işlem doğrulanmamış olarak kalmalıdır.

- [x] **AURA-056 — Uzak cihaz ve akıllı ev.** Mevcut envanter ve yönetilen cihaz sağlayıcılarını kullan. Uzak bilgisayar, Home Assistant, sensör ve fiziksel cihaz yetenekleri yalnız gerçekten bağlı ve izinli hedeflerde açılmalıdır.

**İlgili bileşenler:** `desktop_awareness.py`, `monitor_topology.py`, `windows_screen_driver.py`, `ollama_vision_mcp.py`, `tesseract_ocr_mcp.py`, `opencv_camera_mcp.py`, `visual_task_verification.py`, mevcut MCP Gateway ve yetkili cihaz sağlayıcıları.

### Aşamanın hedef deneyimi

Kullanıcı AURA'ya ekranda ne olduğunu sorabilir, seçilen nesne hakkında araştırma isteyebilir ve izin verdiği bir bilgisayar görevini sohbet içerisinde takip edebilir.

**Puan kazanımı:** AURA'nın metin tabanlı bir asistandan cihazları ve görsel bağlamı kullanabilen bir platforma dönüşmesi.

---

# AŞAMA 5 — 3B modelleme ve el hareketleri

**Başlangıç:** 93/100  
**Hedef:** 96/100  
**Bağımlılık:** Görüntü algılama, HUD, Core görevleri ve izin yönetimi

### 5.1 İnteraktif 3B nesneler

- [x] **AURA-057 — 3B görüntüleyici.** Mevcut HUD içerisindeki 3B nesne yeteneğini kullanıcıya gerçek modelleri inceletebilen bir görüntüleyiciye bağla.

- [x] **AURA-058 — Türkçe komuttan parametrik nesne üretimi.** Mevcut `parametric_mesh.py` motoruyla boyut, şekil ve malzeme parametreleri üzerinden düzenlenebilir modeller oluştur.

- [x] **AURA-059 — İnteraktif model düzenleme.** Kullanıcı nesneye “yüksekliğini artır”, “genişliğini azalt” gibi komutlar verdiğinde ilgili parametre değişmeli ve nesne güncellenmelidir.

- [x] **AURA-060 — Yerel dosya yönetimi.** Üretilen 3B modeller izinli yerel alana kaydedilmeli ve uyumlu formatta dışa aktarılabilmelidir. Görsel önizleme için glTF/GLB değerlendirilecektir.

- [x] **AURA-061 — CAD ve mühendislik görevleri.** Mevcut parametrik tasarım, matematiksel modelleme ve simülasyon yetenekleri düzenlenebilir teknik nesne ve rapor üretimine bağlanmalıdır. Gerçek simülasyon sonuçları model tahmininden ayrılmalıdır.

### 5.2 El hareketleri

- [x] **AURA-062 — El algılama.** Kamera izniyle çalışan mevcut görüntü altyapısına, gerekli lisans ve cihaz uyumluluğu doğrulanmış yerel el pozisyonu algılama motoru bağla. Apple cihazlarında Vision değerlendirilebilir.

- [x] **AURA-063 — Temel hareketler.** İşaret etme, seçme, bırakma, döndürme ve yakınlaştırma gibi hareketler 3B görüntüleyicide kullanılabilmelidir.

- [x] **AURA-064 — Kararlı etkileşim.** Titreme azaltma, düşük güven durumunda bekleme ve hareketin kaybolması halinde güvenli duruş uygulanmalıdır.

- [x] **AURA-065 — Jest ve ses birlikteliği.** Kullanıcı bir nesneyi işaret ederek AURA'ya düzenleme isteği verebilmelidir. Nesne kimliği, görsel sahne ve sesli komut aynı güncel bağlama bağlanmalıdır.

- [x] **AURA-066 — Jest güvenliği.** El hareketleri 3B görünüm kontrolünde kullanılabilir. Dosya silme, harici gönderim veya önemli sistem işlemleri için mevcut açık yetkilendirme akışı korunmalıdır.

### Aşamanın hedef deneyimi

Kullanıcı AURA'dan bir 3B nesne oluşturmasını isteyebilir, nesneyi ekranda inceleyebilir, eliyle döndürebilir, boyutunu sesli komutla değiştirebilir ve düzenlenebilir çıktı alabilir.

**Puan kazanımı:** Gerçek zamanlı 3B etkileşim ve doğal insan-bilgisayar kontrolü.

---

# AŞAMA 6 — Bütünleşik platform ve 100/100 ürün kabulü

**Başlangıç:** 96/100  
**Hedef:** 100/100  
**Bağımlılık:** Önceki geliştirme aşamalarının tamamlanması

### 6.1 Gelişmiş görev ve uzmanlaşma yetenekleri

- [x] **AURA-067 — Uzun süreli görev yönetimi.** Mevcut görev planlama, hedef yönetimi ve koordinasyon bileşenleri çok aşamalı görevlerin ilerlemesini, duraklatılmasını ve güvenli devamını sağlamalıdır.

- [x] **AURA-068 — Uzman sağlayıcılar ve ajanlar.** Mevcut ajan yönetimi ve çalışma koordinasyonu araştırma, yazılım geliştirme, veri analizi ve diğer desteklenen yeteneklere ürün düzeyinde bağlanmalıdır.

- [x] **AURA-069 — Güvenli yazılım geliştirme.** İzole geliştirme, mimari analiz, hata düzeltme ve dokümantasyon yetenekleri ortak kullanıcı akışında çalışmalıdır. GitHub yazma, PR açma veya birleştirme ancak mevcut yetki koşullarıyla gerçekleştirilebilir.

- [x] **AURA-070 — Öğrenilebilir iş akışları.** Kullanıcının açıkça belirlediği tekrarlanabilir görevler mevcut beceri ve iş akışı bileşenlerine bağlanmalıdır. AURA kendi yetkilerini veya güvenlik kurallarını değiştirememelidir.

- [x] **AURA-071 — Kişisel bilgi merkezi.** Görev geçmişi, kullanıcı tarafından izin verilen kişisel bilgiler, araştırmalar ve oluşturulan belgeler mevcut güvenli hafıza üzerinden erişilebilir olmalıdır.

### 6.2 Nihai güvenlik ve sürüm bütünlüğü

- [x] **AURA-072 — Bütünleşik yetki yönetimi.** Tüm araç işlemlerinin gerçek Kernel, PermissionEngine ve MCP Gateway üzerinden geçtiği doğrulanmalıdır. Güvenlik sınırını aşan kestirmeler kapatılmalıdır.

- [x] **AURA-073 — İptal ve kurtarma.** Hizmet yeniden başlatma, depo bozulması, geçersiz veya iptal edilmiş oturum ve güvenli geri yükleme davranışları birleşik adayda korunmalıdır.

- [ ] **AURA-074 — Eski yedek sorunu.** İptal geçmişinden bağımsız, yetkili güncellik kaynağı bulunabiliyorsa mevcut kurtarma mekanizmasına bağlanmalıdır. Kaynak bulunamıyorsa operatör kontrollü güvenli duruş korunmalı ve bildirilmemiş eski yedeği otomatik tespit etme özelliği açık kabul edilmelidir. **İSTİSNA:** Mevcut izinli ortamda yedekten bağımsız, yetkili ve doğrulanmış güncellik kaynağı yok; bildirilen kurtarmada cihaz oturumları kapalı kalır ve eski oturumlar aktarılmaz.

- [x] **AURA-075 — Birleşik sürüm adayı.** Core, Windows, iPad ve iPhone adaylarının uyumlu sürümleri belirlenmeli. Değişen dosyaların bütünlüğü ve bağımlılıkları kontrol edilmelidir.

- [x] **AURA-076 — Sürüm yönetişimi.** `release-manifest.final.json` ve özellik takip kaydı yalnız yetkili süreçle güncellenmelidir. Mühürlü F2.7 güvenlik bileşenleri değiştirilmemelidir.

### 6.3 Son ürün kabulü

Bu kapsamlı kabul yalnız ürün geliştirmeleri tamamlandıktan sonra başlatılacaktır.

- [ ] **AURA-077 — Türkçe kabulü.** Önceden mühürlenen 40 bağımsız vaka ve mevcut 150/40 nihai kabul kapsamı çalıştırılmalıdır. Sonuçlar vaka, model ve sürüm bazında ayrıştırılmalıdır. **İSTİSNA:** Mühürlü bağımsız 40 vaka ve nihai 150/40 paketi erişilebilen aday/Library’de doğrulanamadı; izinli bulutta çalışır hedef model de yok. Önceden kullanılmış C110 senaryoları kör kabulün yerine geçmez.

- [x] **AURA-078 — Gerçek görev kabulü.** Karma görevlerin anlaşılması, koşulların korunması, eksik bilgi alınması, hesap doğruluğu ve tüm çıktıların tamamlanması gerçek kullanıcı yoluyla doğrulanmalıdır.

- [x] **AURA-079 — Araştırma kabulü.** Gerçek kaynaklar üzerinden araştırma, karşılaştırma, çözümleme ve rapor üretimi doğrulanmalıdır.

- [ ] **AURA-080 — Fiziksel cihaz kabulü.** Güncel Windows, iPad ve native iPhone adayları üzerinde sohbet, iptal, yeniden bağlantı, oturum ayrımı ve sesli iletişim ayrı ayrı kabul edilmelidir. **İSTİSNA:** İzinli bulut ortamında fiziksel Windows/iPad/iPhone ve imzalı iPhone adayı yok. CI kurulumu veya kaynak arşivi gerçek cihaz kabulü değildir.

- [ ] **AURA-081 — Görsel ve 3B kabulü.** Gerçek ekran, kamera, nesne analizi, 3B düzenleme ve el hareketi senaryoları tamamlanmalıdır. **İSTİSNA:** İzinli bulutta fiziksel kamera, ekran ve el hareketi donanımı yok. Yerel GLB ve sentetik jest doğrulamaları gerçek görsel kabulün yerine geçmez.

- [ ] **AURA-082 — Performans ve güvenlik kabulü.** ARM64 kaynak tüketimi, uzun kullanım, bağlantı kesintisi, gecikme ve güvenlik sınırları birleşik sürümde değerlendirilmelidir. Kısa sıcak sohbetlerde mevcut 5 saniyelik medyan hedefi izlenmelidir. **İSTİSNA:** Birleşik adayı çalıştıracak izinli ARM64 cihaz ve canlı yerel model yok; x86_64 sentetik ölçümler ARM64 tüketimini, uzun kullanımı veya 5 saniyelik hedefi doğrulamaz.

- [x] **AURA-083 — Son CI ve bütünlük.** Sabit sürüm adayının kapsamlı regresyonları, gerçek CI ve sürüm manifesti geçmelidir. Uzak CI ve yayınlama yalnız ayrıca yetkilendirildiğinde yapılacaktır.

- [ ] **AURA-084 — 100/100 kararı.** Bütün zorunlu kabul alanları doğrulanmadan 100/100 ilan edilmeyecektir. Üretim dağıtımı ve ana dala birleştirme ayrıca Owner onayına tabidir. **İSTİSNA:** 100/100 kararı açık: mühürlü model kabulü, fiziksel cihaz/görsel kabul, ARM64 canlı ölçümü ve bağımsız güncellik kaynağı doğrulanmadı. 100/100 veya üretim onayı verilmedi.

---

## 4. Kilometre taşları

| Aşama | Başlangıç | Hedef | Kullanıcıya kazandırılan yetenek |
|---|---:|---:|---|
| Mevcut | — | 63 | Ayrı çalışan Core, model ve uygulama bileşenleri |
| 1 | 63 | 70 | Tek konuşmada karma görev tamamlama |
| 2 | 70 | 80 | Türkçe muhakeme, hafıza ve güvenilir araştırma |
| 3 | 80 | 87 | Ortak native uygulama ve doğal ses deneyimi |
| 4 | 87 | 93 | Cihaz yönetimi, ekran ve görsel farkındalık |
| 5 | 93 | 96 | 3B modelleme ve el hareketleri |
| 6 | 96 | 100 | Bütünleşik ürün, güvenlik ve nihai kabul |

Bu değerler planlama hedefidir. Her aşamanın tamamlanması otomatik olarak belirtilen puanın kazanıldığı anlamına gelmez.

---

## 5. Mevcut 117 özellik ile eşleştirme

Yeni yol haritası PR #65'teki takip sisteminin yerine geçmeyecektir.

| Mevcut özellik grubu | Öncelikli aşama |
|---|---|
| #1–12 Kişisel hafıza, bağlam ve hedefler | 1–2 |
| #13–22 Ses ve konuşma | 3 |
| #23–34 Masaüstü ve bilgisayar yönetimi | 4 |
| #35–44 Araştırma | 2 |
| #45–64 Yazılım geliştirme ve ajan koordinasyonu | 6 |
| #65–76 Bilimsel modelleme ve araştırma | 2, 5 |
| #77–84 Görüntü ve kamera | 4–5 |
| #85–90 Akıllı ev ve fiziksel cihazlar | 4 |
| #91–98 HUD ve canlı görev arayüzü | 1, 3–5 |
| #99–107 Güvenlik ve denetim | Bütün aşamalar |
| #108–112 E-posta, takvim, veri ve belge | 1–2 |
| #113–114 Oyun ve 3B modelleme | 5 |
| #115 Çeviri ve dil öğrenme | 2 |
| #116–117 Kişisel bilgi merkezi ve raporlama | 2, 6 |

Donanım, sağlayıcı veya izin eksikliği bulunan özellikler ayrı bağımlılık olarak kaydedilecektir. Bir entegrasyonun teknik hazırlığı, gerçek cihazdaki tamamlanmış yetenek şeklinde işaretlenmeyecektir.

---

## 6. Geliştirme takibi

Her görev için aşağıdaki durumlar kullanılacaktır:

- `NOT_STARTED` — Geliştirmeye başlanmadı.
- `IN_PROGRESS` — Kodlama veya entegrasyon sürüyor.
- `IMPLEMENTED` — Somut ürün değişikliği hazır.
- `BLOCKED` — Dış bağımlılık veya güvenlik engeli bulunuyor.
- `VERIFIED` — Görevin kendi gerekli doğrulaması tamamlandı.
- `COMPLETED` — İlgili gerçek kabul ve CI koşulları karşılandı.

Bunlar yol haritasının çalışma durumlarıdır. PR #65'in mevcut şema ve durum anlamları aynen korunacaktır.

Her geliştirme raporunda yalnız şu bilgiler bulunacaktır:

1. Tamamlanan somut değişiklik.
2. Kullanıcının göreceği yeni davranış.
3. Gerekli küçük kontrolün sonucu.
4. Kalan bağımlılık.
5. Bir sonraki geliştirilecek görev.

Tamamlanan görevler tekrar açılmayacaktır. Yeni bir hata bulunursa yalnız ilgili görev yeniden değerlendirilecektir.

---

## 7. Teknik kaynaklar

- [AURA özellik takip kaydı — PR #65](https://github.com/ArdaNTM/AURA/blob/d3259fab5436ae76915cf14802309c76b7657101/docs/22_IMPLEMENTATION/AURA_FEATURE_TRACKER.json)
- [Apple Developer — Kişisel cihaz kurulumu](https://developer.apple.com/help/account/basics/about-your-developer-account/)
- [Microsoft — Windows ekran yakalama](https://learn.microsoft.com/en-us/windows/apps/develop/media-authoring-processing/screen-capture)
- [Apple Vision — El pozisyonu algılama](https://developer.apple.com/documentation/vision/detecting-hand-poses-with-vision)
- [Khronos — glTF 2.0](https://registry.khronos.org/glTF/specs/2.0/html)

## 8. Şu an başlanacak görev

**AURA-001 — Çok parçalı Türkçe isteği tek bir gerçek sohbet akışında değerlendirme ve mevcut Decimal, netleştirme ve taslak bileşenlerine bağlama.**

Bu görevden başlayarak bağımlılık sırasına göre geliştirmeye devam edilecektir. İlk aşamada kapsamlı kabul testi başlatılmayacaktır.
