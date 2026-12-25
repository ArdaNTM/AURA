# React + TypeScript + Vite

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the ESLint configuration

If you are developing a production application, we recommend updating the configuration to enable type-aware lint rules:

```js
export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      // Other configs...

      // Remove tseslint.configs.recommended and replace with this
      tseslint.configs.recommendedTypeChecked,
      // Alternatively, use this for stricter rules
      tseslint.configs.strictTypeChecked,
      // Optionally, add this for stylistic rules
      tseslint.configs.stylisticTypeChecked,

      // Other configs...
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
      // other options...
    },
  },
])

```

You can also install [eslint-plugin-react-x](https://npmx.dev/package/eslint-plugin-react-x) and [eslint-plugin-react-dom](https://npmx.dev/package/eslint-plugin-react-dom) for React-specific lint rules:

```js
// eslint.config.js
import reactX from 'eslint-plugin-react-x'
import reactDom from 'eslint-plugin-react-dom'

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      // Other configs...
      // Enable lint rules for React
      reactX.configs['recommended-typescript'],
      // Enable lint rules for React DOM
      reactDom.configs.recommended,
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
      // other options...
    },
  },
])

```

## Birleşik Windows test adayı (AURA-025)

Bu aday mevcut sohbeti, görev kartlarını, hesap sonucunu, düzenlenebilir taslağı,
iptali ve sohbet geçmişini aynı derlenmiş Electron arayüzünde açar. Normal AURA
kurulumunu değiştirmez ve NTFS ayarları, başlangıç kaydı veya harici servis kurmaz.

- Ayrı bir AURA Core test sürecini yalnızca IPv4 loopback üzerinde, kendi test
  verisi ve bearer yetkisiyle başlat. Çalışan üretim Core'u kullanma.
- Bu çalışma kopyasının `aura-ui` dizininde kilitli bağımlılıkları `npm ci` ile
  yükle, ardından `npm run build` çalıştır. Harici API taban adresi ayarlama.
- Aynı terminalin işlem ortamında izole Core'un
  `AURA_API_BEARER_TOKEN` değerini tanımla. Anahtarı komut argümanı, Vite
  değişkeni veya kaynak dosyası yapma.
- Örnek: `npm run desktop:candidate -- D:\AURA-test\profiles 15173 18000`.
  Son iki argüman ayrı, boş arayüz portu ve çalışan izole Core portudur.
  Her açılış belirtilen dizinde yeni bir Electron profili oluşturur. Pencere
  kapatılınca aday arayüz sunucusu durur; önceden başlatılmış Core'a dokunulmaz.

Aday, NSIS yükleyicisi veya sürüm onayı değildir. Fiziksel Windows kabulü ve
yükleyici doğrulaması ayrı aşama kayıtlarıdır.

## NSIS test yükleyicisi (AURA-028)

Repo, Electron Builder 26.18.0 ile x64, imzasız ve kullanıcı bazlı ayrı bir
test paketi tanımlar. Windows CI temiz kurulum, bağımsız manifest, bozuk/eksik
dosyada güvenli duruş, kaldırma ve yeniden kurulum için geçici klasör kullanır.

Kurulu test adayını yalnız ayrı bir test Core ile çalıştır. Boş, ayrı bir profil
üst dizinini `AURA_CANDIDATE_ROOT`, iki ayrı yerel portu `AURA_UI_PORT` ve
`AURA_CORE_PORT`, test Core'un yetkisini süreç ortamındaki
`AURA_API_BEARER_TOKEN` üzerinden ver. Kurulum paketine gizli bilgi konmaz.
Yükleyici ayrı kimlik kullanır, mevcut AURA veya Core'u başlatmaz, oturum
verilerini kaldırma sırasında silmez. Fiziksel bilgisayarda test edilecekse
ayrı D: dizini kullanılır; paket imzalı bir üretim dağıtımı değildir.

Paketleme biçimi: [Electron Builder NSIS](https://www.electron.build/v26/docs/nsis/).

## Seçili ekrandan veya pencereden tek kare (AURA-046)

Görüntü stüdyosunda kaynak türünü ve izin kutusunu kullanıcı seçer. Yerel
tarayıcı güvenli sistem seçicisini; Windows Electron adayı ise kullanıcı
hareketine ve ana pencereye bağlı yerel Electron iletişim kutusunu kullanır.
Liste önizleme pikselleri yüklemez. Son seçim doğrulanmıyorsa, ses de
istenirse veya kullanıcı vazgeçerse kare alınmaz. Seçilen kaynaktan bir
kare gösterilir, akış hemen kapanır. Analiz ayrı kullanıcı eylemidir.

[Electron: display media istekleri](https://www.electronjs.org/docs/latest/api/session#setdisplaymediarequesthandlerhandler-opts)
· [Electron: ekran kaynağı seçimi](https://www.electronjs.org/docs/latest/api/desktop-capturer)

### Seçilen karede nesne tahmini

Ekran önizlemesi veya açık kamera, ayrı düğmeye basıldığında yerel modele yalnız bir kare gönderir. Core'da `AURA_SELECTED_VISION_ENABLED=1` ve yerelde kurulu `AURA_VISION_MODEL` gerekir; bu ayar tek başına izin vermez. Yetkili `local_owner` için `vision.image.describe` yeteneğine `vision/consented/image` kapsamında ayrı okuma izni gerekir. Sonuç sınırlı genel kategorilerde model tahminidir; kişi adı, kişi kimliği veya otomasyon koordinatı gösterilmez.

Onaylı karedeki ekran bilgisi, HUD'un kullandığı [yerel Electron ekran düzeninden](https://www.electronjs.org/docs/latest/api/screen) alınır. Kaynağın hangi monitörde olduğu yalnızca [sistem açıkça bir eşleşme bildirdiğinde](https://www.electronjs.org/docs/latest/api/structures/desktop-capturer-source) gösterilir. DIP konumu fiziksel piksel veya fare tıklama koordinatı değildir. Ekran düzeni geçicidir ve Core'a gönderilmez.

Şeffaf HUD (Ctrl+Alt+H), ana pencere kapalıyken de mevcut nesne ve bilgi panellerini açar. "Ekran veya pencere seç · OCR konumu" aynı onaylı tek kare akışıdır. Vurgular yalnızca o kare içindeki ölçülmüş OCR sözcük konumlarını gösterir; model tahminleri metin olarak kalır. HUD tekrar tıklama geçişine alındığında açık kare temizlenir.

### Sohbetten izinli dosya ve uygulama işlemleri

Sohbetin **Dosya ve uygulama işlemleri** kartı mevcut yerel belge okuyucusunu açar. Alıntılar kaynak konumuyla yalnız yerel sohbete eklenir; istenirse ayrı bir düz metin dosyası olarak indirilir. Kaynak dosya değiştirilmez; klasör tarama, otomatik üzerine yazma veya silme yoktur.

Uygulama kartı yalnız önceden yapılandırılmış yönetilen uygulama kimliğini kabul eder. Aynı makinedeki Core mevcut MCP Gateway üzerinden ayrı Owner onayı ister. Bağımsız incelemenin ardından kullanıcı ikinci kez düğmeye basar; yürütülebilir dosya, argüman veya izin sohbetten değiştirilemez. Windows için mevcut manifest/NTFS doğrulama sınırı bu kartla değiştirilmez.

Sağlayıcının işlem sonucunu bildirmesi ile dış etkisinin doğrulanması ayrı durumlardır. Görev yanıtındaki `external_verification` alanı kullanılmalıdır; araç cevabı içindeki serbest metin veya benzer adlı JSON bir makbuz değildir. Sağlayıcı makbuzu yoksa durum doğrulanmamış kalır. Makbuz alınsa bile bu yalnız sağlayıcının kabulünü bildirir, e-posta teslimi veya fiziksel hareketi kanıtlamaz.

**Bağlı ev cihazları** kartı yalnız önceden kayıtlı ve izinli Home MCP envanterini okur. Bir varlığın durumu için aynı sağlayıcının güncel envanteri ve o varlığa ayrı okuma izni gerekir. Genel ağ keşfi veya Home Assistant komutu yoktur. Akıllı anahtarın mevcut komut yolu ayrıca yakın zamanda ayrı izinle alınmış, aynı cihaza ait imzalı bir durum örneği ve tek kullanımlık Owner onayı ister. Bir mobil oturum tek başına uzak masaüstü bağlantısı değildir.

HUD'daki **Kendi 3B modelini aç (.glb)**, kullanıcının seçtiği gömülü geometrili GLB'yi yerelde açar. Asıl model geometrisi tel kafes olarak, birleşik sahne ya da tek parça halinde döndürülebilir ve yakınlaştırılabilir. Bu görüntü temsilî hologramdan ayrıdır; dış kaynaklar, dokular veya animasyonlar çalıştırılmaz. HUD tıklama geçişine döndüğünde model önizlemesi kapanır.

HUD'da **Türkçe komutla 3B model oluştur** seçeneği, örneğin `kutu genişlik 30 mm, derinlik 2 cm, yükseklik 15 mm, malzeme ahşap oluştur` komutuyla kapalı bir geometri üretir. Kutu ve katı silindir desteklenir. Ölçüler önizlemede düzenlenebilir. Malzeme yalnız rengi temsil eder; yapısal değerlendirme, üretim onayı veya cihaz işlemi yapılmaz.

Geçerli prototip yalnız **Bu modeli yerel GLB olarak indir** düğmesiyle dışa aktarılır. [glTF 2.0](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) dosyası metre ölçeğinde, tek dosyalı ve dış kaynaksızdır; aynı HUD görüntüleyicisinde tekrar açılabilir. Kaydetme konumu ve varsa dosya değiştirme onayı tarayıcıya aittir.

**Teknik rapor ve sayısal simülasyon**, seçili prototipin analitik ve üçgen örgü hacmini ayrı gösterir. Bir boyutlu yay-kütle örneği ayrı girilen fizik parametrelerinden RK4 ile hesaplanır; model renginden mekanik özellik çıkarılmaz. Dil modeli tahmini, fiziki deney veya yapısal uygunluk iddiası değildir.

Kurulu Windows test adayı, isteğe bağlı `AURA_HAND_WORKER_ASSET_DIR` için geliştirici arayüzüyle aynı yerel el algılama yolunu kullanır. Paket yalnız uygulama kodunu ve özet listesini içerir. [OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models) ONNX modelleri (Apache-2.0) ve [ONNX Runtime Web 1.22.0](https://github.com/microsoft/onnxruntime/tree/v1.22.0/js/web) (MIT) otomatik indirilmez. Dosyalar eksikse veya özetleri farklıysa el motoru kapalı kalır. Kamera yine ayrı açık izinle çalışır; worker ağ bağlantısı kuramaz.

Parametrik modelde **İşaret ederek sesli düzenle** yalnız o anda işaret edilen, ekranda görünen geometriye bağlanır. Mikrofon ayrı düğmeyle en fazla dört saniye açılır. Yerel STT metni taslak olarak gösterilir; yalnız kullanıcı taslağı yeniden onaylarsa modelin boyutu değişir. El kaybolur veya model değişirse eski ses taslağı iptal edilir. Bu akış dosya veya sistem işlemi çağırmaz.
