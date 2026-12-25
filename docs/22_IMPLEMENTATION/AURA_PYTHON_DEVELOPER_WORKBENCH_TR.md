# Yerel Python geliştirme çalışma alanı

AURA'nın araçlar panelinde kullanıcı tarafından verilen Python kaynak metnini incele, kesin metin değişikliğini önizle, modüller arası bağımlılıkları ve API belgesi taslağını gör. Kaynaklar çalıştırılmaz, diskteki yollar okunmaz, düzenleme uygulanmaz. Bulgular statiktir; doğrulanmış hata veya güvenlik sonucu değildir.

- Düzeltme, son incelenen kaynak özeti ve tam bir kez görülen metin parçası üzerinden hesaplanır. Kaynağı değiştirirsen yeniden incele.
- Yalıtılmış sözdizimi denetimi ayrı bir kullanıcı onayı, güncel kaynak özeti ve mevcut Gateway üzerinden değerlendirilen Permission Engine `sandbox.python.syntax` / `local-sandbox/syntax` izni ister. Mevcut Docker çalıştırıcısında sabit bir kontrol programı yalnız derletir, kaynak modülü içe aktarmaz veya çalıştırmaz. Yerel Docker veya sabitlenmiş imaj yoksa kontrol yapılmaz; ana bilgisayarda yürütme yoktur.
- Sözdiziminin geçmesi testlerin geçtiği anlamına gelmez. Bu panel GitHub'a yazmaz, PR açmaz veya birleştirmez. Depo işlemleri mevcut ayrı yetki akışlarında kalır.

Yerel sözdizimi sağlayıcısı varsayılan kapalıdır; operatör yalnız gereken kurulumda `AURA_WORKBENCH_SYNTAX_ENABLED=1` ile kaydeder. Bu ayar çalıştırma izni vermez.
