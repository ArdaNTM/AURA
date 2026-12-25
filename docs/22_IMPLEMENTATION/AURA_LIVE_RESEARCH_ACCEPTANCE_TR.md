# AURA-079: gerçek belge kaynaklarıyla araştırma kabulü

25 Aralık 2026'da, önce izin bulunmayan istek reddedildi. Ardından aynı gerçek Kernel ve MCP Gateway içinde yalnız bu deneye ait, açık okuma izni olan bir kimlikle mevcut stdio araştırma sağlayıcısı şu birincil belgeleri doğrudan aldı:

- [Python 3.13: decimal](https://docs.python.org/3.13/library/decimal.html), HTTP 200; alınan kısmın SHA-256 değeri `7daab514e054983e7d461b21fa7eb8766a69966b306ef516fba6aac969d8f6f3`.
- [PostgreSQL 17: Numeric Types](https://www.postgresql.org/docs/17/datatype-numeric.html), HTTP 200; SHA-256 `9dc31a2543c9522bf45396e4ade3302ee7370dc545e5bc199185da747742eea2`.

Kaynaklar uygulama aritmetiği ve veri tabanı depolama türünün farklı sorumlulukları açısından karşılaştırıldı; ortak performans ölçümü olmadığı belirtildi. İki kesin URL, kanıt özeti ve kaynak uyarıları Markdown, CSV, Word ve HTML çıktılarının her birinde kontrol edildi. Rapor kaynak metinlerini bütünüyle kopyalamaz.

Bu, sabit birincil kaynakların canlı alınması ve rapora işlenmesi kanıtıdır. Açık internet arama sıralaması, model sentezi veya otomatik doğruluk onayı değildir. Core ortamında `PYTHONPATH=core/src python scripts/check-live-research-sources.py --output <yeni-dizin>` komutuyla yeniden çalıştırılır.
