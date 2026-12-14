# AURA aday paketlerinin GitHub kontrolü

**AURA Oracle paired candidate reproducibility** iş akışı, Core veya web
paketlerini etkileyen bir PR geldiğinde ya da elle çalıştırıldığında
aynı depo commit’inden iki bağımsız paketleme yapar. Linux üzerinde
Python 3.13.5, Node.js 24.24.0 ve beraberindeki npm 11.21.3 beklenir.
Web paketleyici, depodaki npm bağımlılık kilidini kullanır.

İş akışı iki aday dizinini ayrı ayrı doğrular, sonra Core arşivini, web
ZIP’ini ve aday bildirimini bayt bayt karşılaştırır. Web ZIP’inin iç
dosya özetlerini ve Core arşivi açıldıktan sonra hazırlık ağacını da
kontrol eder. Üç dosyayı indirme alanına yüklemez, sürüm yayımlamaz ve
hiçbir sunucuya kurulum yapmaz. Çalıştırılan paketin kaynağı kontroldeki
checkout commit’idir; SHA-256 sonucu bir dağıtım imzası değildir.

Yerelde aynı komutu kullanmak ve teslim sonrası doğrulamak için
[aday paketleri reçetesine](CANDIDATE.tr.md) bak. Bu kontrol, ayrı ARM64
Core açılış kontrolü, tarayıcı–Core bağlantısı, Oracle kurulumu veya gerçek
cihaz provası yerine geçmez.
