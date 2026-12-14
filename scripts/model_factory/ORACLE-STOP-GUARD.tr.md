# Oracle A10 maliyet koruması: etkinleştirilmemiş durdurma sınırı

Bu modül OCI hesabına bağlanmaz, kimlik bilgisi okumaz, zamanlayıcı kurmaz ve
onay üretmez. Onaylı uygulama ve kimlik katmanı ileri tarihte bağlanırsa yalnız
mevcut, ayrı eğitim A10 VM'si için maliyet koruma amacıyla **STOP** isteği
gönderebilir. Çağrıdan önce eğitim/checkpoint güvenli kapanışını doğrulamak
ve gerektiğinde kesintili duruşa açık yetki almak çağıranın görevidir: STOP
anlık güç keser. Yeni kaynak, start, terminate, delete ve rezervasyon yoktur.
Deneme ortamı dışında bağlantı veya IAM politika değişikliği yapılmadı.

`plan(scope)` hiçbir dış veya yerel değişiklik yapmaz. Kimlik pinleri, doğrudan
tenancy altında aktif ayrılmış compartment, tam instance OCID ve A10 şekli,
tam freeform/defined etiketler doğrulanmadan STOP denenmez. Tek seferlik,
süreli onay doğrulayıcısı dış uygulama tarafından sağlanır; `reconcile` kendi
onayı yerine geçmez. En fazla üç belirsiz ulaşım denemesi aynı ETag ve retry
token ile yapılabilir; ETag değişirse, süresi biterse veya sınır dolarsa
otomatik işlem durur. Gönderim kabulü terminal durum değildir; sonraki
`reconcile` ayrı bir anlık okuma ile STOPPED durumunu gözler. Süre geçtiğinde
manuel OCI kontrolü gerekir; yeni zamanlayıcı veya yeniden başlatma yapmaz.

Kullanılacak OCI SDK istemcileri sınırlı bağlantı/okuma zaman aşımı, pasif SDK
retry ve en az gerekli IAM yetkileriyle ayrı onay kapsamında kurulmalıdır.
Bütçe kapısı başlangıç, ayrılmış saatlik yaklaşık fiyat ve durdurma payından
türeyen muhafazakâr **zaman sınırıdır**, gerçek fatura sayacı ya da sert harcama
garantisi değildir. OCI VM.GPU.A10 serisinde STOPPED hesaplama ücretini
durdurabilir; boot/volume ve diğer ücretler devam edebilir. Gerçek ödeme
kaydı ayrıca doğrulanmalıdır. OS içinden kapanma, OCI compute stop değildir.

Resmî başvuru:
- [OCI durdurma ve anlık STOP](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/restartinginstance-stop-instance.htm)
- [Durdurulmuş kaynak ücretleri](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/resource-billing-stopped-instances.htm)
- [OCI Python ComputeClient](https://docs.oracle.com/en-us/iaas/tools/python/latest/api/core/client/oci.core.ComputeClient.html)

`python -m unittest discover -s tests/model_factory -p test_oracle_stop_guard.py -v`
bütünüyle çevrimdışı, sahte SDK istemcileriyle çalışır.
