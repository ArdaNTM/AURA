# AURA ürün girişlerinde araç yetkisi

- Python çalışma alanının yalıtılmış sözdizimi denetimi gerçek Kernel kaydı, MCP Gateway ve Permission Engine kullanır. Sağlayıcı yalnızca sabit bir derleme denetimi çalıştırır; kullanıcı kodunu yürütmez. Ayrı ve açık `sandbox.python.syntax` izni olmadan çalışmaz.
- Eski `/api/perception/screen/describe` adresi yalnız kimliği doğrulanmış yerel kullanıcı adına, mevcut HUD ekran okuma akışına gider. Bu yol aynı yerel Owner onayı, parmak izi ve tek kullanımlık onay tüketimini uygular. İstek gövdesindeki kullanıcı adı veya `confirmed` alanı tek başına yeterli değildir.
- Doğrudan Python ve model-döngülü Python HTTP uçları kaldırıldı (kimliği doğrulanmış isteğe 410). Mevcut ayrı onaylı CodeAct yoluna yeni yetki verilmedi. Eski doğrudan bildirim yolu da kapalıdır; mevcut iç olay bildirimi ayrı kalır.
- Metin ve hesap gibi dış etkisi olmayan yerel işlemler araç erişimi veya güvenlik yetkisi sayılmaz. Bu kontrol, fiziksel ekran donanımını veya tüm üretim yapılandırmalarını doğrulamaz.

Yerel sözdizimi sağlayıcısı varsayılan kapalıdır; operatör yalnız gereken kurulumda `AURA_WORKBENCH_SYNTAX_ENABLED=1` ile kaydeder. Bu ayar çalıştırma izni vermez.
