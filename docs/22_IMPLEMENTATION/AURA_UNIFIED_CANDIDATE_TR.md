# AURA birleşik aday doğrulaması

Uyumlu aday seti aynı Git kaynak ağacından seçilir: Python 3.13 Core (`core/uv.lock`), kilitli Electron/Vite kullanılan Windows test paketi ve hem iPad hem iPhone hedefi olan Apple Swift Playground kaynak paketi. Sürüm numaralarının eşit olması gerekmez. Mobil sözleşme, eşleştirilmiş cihaz için mevcut `/device/v1` sohbeti, yetenek ve görev durumu uçlarını kullanır.

Temiz aday dalında:

1. Core kilidini ve mevcut regresyonları doğrula.
2. `aura-ui` altında kilitli bağımlılıklarla `npm run build` çalıştır; `node packaging/prepare-windows-candidate.mjs <boş-mutlak-dizin>` ile yeni test paketi yükünü hazırla.
3. `python3 apps/ipad/scripts/package_candidate.py <yeni-zip>` ile Apple kaynak paketini oluştur.
4. `python3 scripts/verify-unified-candidate.py --windows-stage <dizin> --apple-zip <zip> --output <yeni-json>` ile makbuzu dosyaya kaydet. Betik mevcut sürüm kilidini, Windows dosya envanterini ve sürümlerini, Swift arşivindeki her dosyayı ve kaynak ağaç kimliğini denetler. Var olan makbuzu değiştirmez.

Makbuz imza veya dağıtım onayı değildir. Windows'taki NSIS kurulum testi ve iPad/iPhone üzerinde gerçek derleme, kurulum, ses ve ağ kabulü ayrı kanıtlardır. Özellikle iPhone kaynak ZIP'i imzalı uygulama değildir.

Ordinary candidate PR'ları ayrıca salt okunur `AURA Candidate Release Governance` denetiminden geçer. Bu denetim özellik kanıt kaydındaki ve mühürlü F2.7 dosyalarındaki değişiklikleri reddeder; sürüm kilidini ve kanıt envanterini yeniden doğrular. `.github/CODEOWNERS` ilgili dosyaları depo sahibinin incelemesine yönlendirir. Bu dosya tek başına GitHub dal koruması veya üretim onayı oluşturmaz. Ayrı bir F2.7 ya da özellik kanıtı değişikliği varsa aday PR'ına eklenmez.

Son aday denetiminde, yayıncının bellek güvenliği gerekçesiyle geri çektiği PyAV 19.0.1 yerine aynı sürüm ailesindeki düzeltme olan [PyAV 19.0.2](https://pypi.org/project/av/19.0.2/) kilitlendi. Core bağımlılık kilidinin tamamı son dosya envanterine dahildir. Bu, uygulamadaki normal ses kapsayıcıları için regresyon denetimi gerektirir; fiziksel ses kabulü değildir.
