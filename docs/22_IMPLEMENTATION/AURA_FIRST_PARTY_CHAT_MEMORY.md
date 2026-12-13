# AURA'nın birinci taraf sohbet hafızası

Hafıza, AURA'nın geçmiş konuşmalardan ilgili bağlamı seçmesini sağlar; LLM'yi
eğitmez veya yanıt üreten modelin yerini almaz. Yanıt üretimi için seçili bir
çıkarım sağlayıcısı yine gerekir. Hatırlanan metin, izin veya komut değildir.

| Kurulum | `AURA_CHAT_MEMORY_ENABLED` | `AURA_CHAT_MEMORY_VECTOR_ENABLED` |
| --- | --- | --- |
| Varsayılan: otomatik sohbet hafızası kapalı | `0` | fark etmez |
| Yalnız AURA'nın yerel SQLite deposu | `1` | `0` |
| Yerel depo ve isteğe bağlı Ollama/Qdrant hafızası | `1` | `1` (varsayılan) |

- Yalnız SQLite seçeneği, ilgili kayıtları AURA içinde deterministik olarak
  bulur; hafıza için Ollama embedding veya Qdrant çağrısı yapmaz. Yerel depolama
  gerekir. Uzak depolama modunda sessizce yerel dosya oluşturmaz.
- Hibrit düzende SQLite araması, isteğe bağlı vektör servisinin zaman aşımına
  uğraması veya hata vermesi halinde de kullanılabilir. Her sorgu, API'nin
  kimliğini doğruladığı kullanıcı kapsamıyla sınırlıdır. Dönen komut benzeri
  metinler yanıt üreticisine yalnızca güvenilmeyen referans verisi olarak gider.
- Hafıza açıkken normal `/api/assistant/respond` ve akışlı
  `/api/assistant/respond/stream` son kullanıcı mesajını ve yanıtı yerel bölüm
  kaydı olarak saklayabilir. Akışta modelin normal bitişi ve son NDJSON
  iletisinin sunucu tarafından gönderilmesi beklenir. Kısmi, token sınırında
  kesilen, boş, hata alan veya sunucunun bağlantı kesintisi gözlediği yanıtlar
  saklanmaz. HTTP gönderiminden istemcinin ekranda ne gördüğü çıkarılamaz.
- Akışlı kayıt yalnızca AURA'nın birinci taraf deposuna yazılır; hibrit okuma
  etkin olsa bile akışlı yanıt vektör deposuna kopyalanmaz. Kayıt, istemci
  geçmişini, araştırma eklerini veya modelin düşünce izini içermez. Mevcut
  normal sohbetin isteğe bağlı vektör davranışı değişmez.
- Sunucuda yerel mod kullanılacaksa `AURA_DATA_DIR` altında kalıcı, özel erişimli
  bir disk kullanın. `AURA_MEMORY_DB` ile belirlenen konum da aynı koşulu
  karşılamalı. Bu değişiklik otomatik saklama süresi, içe aktarma veya cihazlar
  arası hesap eşlemesi eklemez.
