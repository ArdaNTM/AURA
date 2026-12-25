# Yerel kişisel bilgi merkezi

Belgeler panelinde kişisel not, araştırma raporu, belge kaynak raporu ve görev geçmişi ayrı görünümlerdir. Araştırma ve belge kartlarından yalnızca kullanıcı onay verirse kayıt yapılır. Belge raporunda alıntılar yalnızca alıntı seçeneği açıkken eklenir. Kayıtlar talimat, doğrulanmış kaynak veya dışa gönderim kararı değildir.

Yerel kurulumda `AURA_PERSONAL_HUB_ENABLED=1` mevcut SQLite episodik hafızayı ve kapsamlı MCP sağlayıcısını bağlar; varsayılan kapalıdır. Hiçbir erişim izni otomatik oluşturulmaz. Her işlem Core Gateway ve Permission Engine'de ayrı değerlendirilir:

- Kayıt: `aura.memory.episodic.write`, kapsam `memory/episodic/<doğrulanmış kullanıcı>`.
- Kategoride ara: `aura.memory.episodic.read`, aynı kullanıcı kapsamı.
- Görev geçmişi: `aura.memory.task-history.read`, ayrı kapsam `memory/task-history/<doğrulanmış kullanıcı>`. Yalnız aynı kullanıcının belirtilen göreve ait yaşam döngüsü notları, en çok 20 kayıt.

Arama, mevcut hafızanın en fazla 100 eşleşmesini tarar ve en çok 16 kategori sonucu gösterir. Kullanıcı kimliği istemci tarafından seçilemez. Panel otomatik dosya taramaz, modele hafıza aktarmayı başlatmaz ve mevcut onaylı silme mekanizmasını değiştirmez. Bu bir veri şifreleme veya yedeklerden silme garantisi değildir.
