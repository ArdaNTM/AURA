# Yönetilen uzmanlık profilleri

Yönetilen bir hedefte her aşama, yalnızca sunucunun mevcut operasyon izin listesinden planlanır. Uzmanlık, seçilen operasyonun isteğe bağlı `specialist_role` alanıdır: `researcher` (araştırma), `coder` (yazılım), `analyst` (veri analizi) veya `generalist` (diğer desteklenen işler). Bu alanı model, istemci veya bir araç yanıtı atayamaz.

- `AURA_AUTONOMY_OPERATIONS` içindeki mevcut bir operasyonu etiketlemek için `specialist_role` eklenir. Etiket kendi başına operasyona izin vermez.
- `AURA_AUTONOMY_SPECIALISTS` bir JSON dizisidir. Her profil için `profile_id`, `role`, `capability_id`, `provider_id` ve isteğe bağlı `priority` kullanılır. Kimlikler mevcut yerel kayıtlarla eşleşmeli; sırf bir profil oluşturmak için yeni yetenek veya sağlayıcı kaydetmeyin.
- Etiketli operasyon için eşleşen profil yoksa yapılandırma kabul edilmez. Planlamada mevcut sağlıklı sağlayıcının eşleşen profili yoksa o plan çalıştırılmaz. Yüksek/kritik riskli sağlayıcılar bu seçimden yararlanamaz.
- Paneldeki “Planlanan uzmanlık” planlama bilgisidir; doğrulanmış ajan kimliği, verilen yetki, başarılı işlem ya da sabitlenmiş sağlayıcı garantisi değildir. Gerçek çağrıda sağlayıcıyı mevcut MCP Gateway çözümler ve Permission Engine güncel izni denetler. Bir profil, duraklatılmış aşama için eski izni saklamaz.

Uzmanlık tanımlanmamış işlerin davranışı değişmez. Yönetilen çalışma, kendi mevcut ayarıyla açıkça etkinleştirilmedikçe kapalıdır.
