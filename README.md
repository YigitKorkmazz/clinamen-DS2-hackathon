# clinamen — DS2 Hava Kalitesi Agent’ı

Slovenya’nın **Murska Sobota** şehrine ait hava kalitesi verilerini anlaşılır cevaplara dönüştüren, DS2 Hackathon için geliştirilen bir asistan.

Kullanıcı sorusunu yazar; agent uygun Python aracını seçer, araç veriyi alıp hesaplar, sonuç açıklama ve grafiklerle gösterilir. Kullanılan sensörler, dönem, kaynaklar ve eksik veri uyarıları cevabın yanında görülebilir.

**Yerel geliştirmede sentetik sample veri kullanılır.** Veri repoda hazırdır; ayrıca veri indirmek veya veritabanı kurmak gerekmez. Gerçek DS2 verisine geçmek için Connector endpoint’leri ve her veri setine ait token gerekir.

## Hızlı başlangıç

Gerekenler:

- **uv** ve **Python 3.12**. Proje Python sürümünü `>=3.12,<3.13` olarak sınırlar; uv gerektiğinde uygun Python sürümünü indirebilir.
- Çalışan **Ollama** ve `llama3.1:8b` modeli.
- Bağımlılıkları ve modeli ilk kez indirmek için internet bağlantısı.

Repoyu klonladıktan sonra proje klasöründe:

```bash
ollama pull llama3.1:8b
uv sync --frozen
uv run uvicorn app.main:app --port 8080
```

Ollama masaüstü uygulaması açıksa ayrıca servis başlatmaya gerek yoktur. Terminal sürümünü kullanıyorsanız `ollama serve` komutunu ayrı bir terminalde çalıştırın.

Uygulamayı [http://localhost:8080](http://localhost:8080) adresinden açın.

**`.env` zorunlu değildir.** Varsayılan ayarlar sample veri ve yerel Ollama ile çalışır:

```dotenv
DATA_MODE=sample
LLM_PROVIDER=ollama
LLM_MODEL=llama3.1:8b
OLLAMA_BASE_URL=http://localhost:11434/v1
```

`localhost`, uygulamanın çalıştığı bilgisayarı ifade eder. Her ekip üyesi kendi bilgisayarındaki Ollama’ya aynı adresle bağlanabilir.

## İlk deneme

Sohbet ekranına şu soruyu yazın:

> On how many days from 2026-11-08 to 2026-11-14 was the PM10 daily limit exceeded at sensor 5401?

Sample veriye göre beklenen sonuç **4 gün**; aynı dönemin PM10 ortalaması **47,9 µg/m³**. Günlük sınır kontrolü, dönem ortalamasından ayrı hesaplanır.

**Sources** düğmesiyle grafik, sensörler, dönem ve kaynak kayıtlarını açabilirsiniz. Sample modunda kaynak türü **Sample data** görünür.

Diğer örnek sorular:

- `Which air quality sensors are available, and what do they measure?`
- `Compare PM10 averages across all sensors from 2026-11-08 to 2026-11-14.`
- `And the week before that?`
- `What was the PM2.5 average at the Rakičan sensor?`

Mevcut agent talimatı cevapların **İngilizce** verilmesini ister.

## Mimari

```text
Sohbet ekranı — HTML / CSS / JavaScript
    ↓ POST /api/chat
FastAPI + session geçmişi
    ↓
Pydantic AI — tek agent
    ├─ find_sensors
    ├─ summarize_air_quality
    └─ compare_sensors
           ↓
    Python hesaplamaları
           ↓
    Repository — ham alanları sensör ve ölçümlere dönüştürme
           ↓
    Connector — HTTP, token, sayfalama, önbellek, kaynak kaydı
           ↓
    SampleTransport + sample_data/ veya gerçek DS2 Connector

Araç sonuçları → model açıklaması → cevap kontrolü → ekran
```

Model hangi aracı kullanacağını seçer. Ortalama, en yüksek değer, veri tamlığı ve sınır aşımı hesaplamaları Python’da yapılır. Modele ham veri yığını yerine hesaplanmış özetler ve kodun yazdığı sonuç cümleleri (`facts`) gönderilir.

`answer_check.py`, cevaptaki sayıların, kirleticilerin, tarihlerin ve bazı yorumların araç sonuçlarıyla tutarlılığını kontrol eder. Sorun bulursa modelden cevabı yeniden yazması istenir. Denemeler sonuç vermezse eldeki kod tarafından üretilmiş sonuç cümleleri gösterilir; kullanılabilir sonuç yoksa API hata döndürür. Bu kontroller her anlatım hatasını yakalama garantisi vermez.

Kaynaklar, veri çekme zamanı, önbellek durumu, grafikler ve uyarılar kod tarafından kaydedilir.

## Agent araçları

| Araç | Görevi |
| --- | --- |
| `find_sensors` | Sensörleri listeler; konum veya kirleticiye göre filtreler. |
| `summarize_air_quality` | Tek sensörün seçilen kirletici ve dönemdeki ölçümlerini, eksiklerini ve sınır kontrollerini özetler. |
| `compare_sensors` | Aynı kirletici ve dönemde sensörleri **dönem ortalamasına göre** sıralar; eksik karşılaştırmaları bildirir. |

Kirletici kodları: `pm10`, `pm25`, `no2`, `o3`, `pm1`. Bir kodun desteklenmesi, her sensörde o ölçümün bulunduğu anlamına gelmez.

### Dönem seçimi

- Açık tarihler için `start_date` ve `end_date` kullanılır; son gün dahildir.
- `weeks_before_latest=0`, verideki en yeni ölçümle biten son yedi günlük aralığı seçer.
- `weeks_before_latest=1`, ondan önceki yedi günlük aralığı seçer.
- Dönem parametreleri verilmezse araç son yedi günlük aralığa döner. Bu aralık bugünden değil, verideki son tarihten hesaplanır.
- Açık tarihlerle birlikte gönderilen `weeks_before_latest=0` yok sayılır; sıfırdan farklı bir hafta değeriyle açık tarihlerin birlikte kullanılması hata üretir.

**Seçenek butonlarıyla dinamik açıklama isteme akışı henüz uygulanmış değildir.** Mevcut prompt belirsiz sorularda kısa bir takip sorusu ister; backend’de yapılandırılmış seçenekli bir akış yoktur.

## Sample veri

| Dosya | İçerik |
| --- | --- |
| `sample_data/air_sensors.json` | 5 sentetik sensör; isim, konum, koordinat ve ölçülen kirleticiler. |
| `sample_data/air_measurements.json` | 1–21 Kasım 2026 arasındaki 2.472 saatlik ölçüm kaydı. |

Veride kirlilik artışı, boş ölçümler, Bakovci sensöründe iki günlük kesinti ve Rakičan sensöründe PM2.5 eksikliği bulunur. PM1 ölçüm alanları boştur.

Sensör isimleri, konumları ve değerler **gerçek değildir**. Üretici kodun açıklamasına göre ölçüm alanları hackathon rehberindeki örneğe dayanır; sensör metadata biçimi tahminidir. Gerçek endpoint’lerle uyum ayrıca doğrulanmalıdır.

Sample veriyi yeniden üretmek için:

```bash
uv run python scripts/make_sample_data.py
```

Bu komut mevcut iki sample JSON dosyasını yeniden yazar.

## Yapılandırma

Ayarları değiştirmek için henüz `.env` dosyanız yoksa:

```bash
cp .env.example .env
```

Dosya zaten varsa doğrudan düzenleyin. Ayarları değiştirdikten sonra uygulamayı yeniden başlatın.

| Değişken | Varsayılan | Açıklama |
| --- | --- | --- |
| `DATA_MODE` | `sample` | `sample` veya gerçek veri için `connector`. |
| `LLM_PROVIDER` | `ollama` | `ollama`, `anthropic` veya otomatik testler için `test`. |
| `LLM_MODEL` | `llama3.1:8b` | Sağlayıcıda erişilebilir model adı. |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Yerel modelin API adresi. |
| `LLM_MAX_TOKENS` | `4000` | Model cevabının token sınırı. |
| `PAGE_SIZE` | `200` | Veri isteğindeki sayfa boyutu. |
| `MAX_PAGES` | `25` | Bir veri çekiminde okunacak sayfa sınırı. |
| `CACHE_TTL_SECONDS` | `900` | Connector cevabının önbellekte tutulma süresi. |
| `MEASUREMENTS_TIME_FILTER` | `true` | İsteklerde `fromTime` / `toTime` gönderir. |
| `AUTH_SCHEME` | Boş | Token doğrudan gönderilir; endpoint gerektiriyorsa `Bearer` seçilir. |

Anthropic kullanmak için `LLM_PROVIDER=anthropic`, erişiminiz olan bir model için `LLM_MODEL` ve `ANTHROPIC_API_KEY` ayarlanır. Sağlayıcıyı değiştirmek model adını otomatik değiştirmez. Yerel Ollama için Anthropic anahtarı gerekmez.

## Gerçek DS2 verisine geçiş

İlk sürüm yalnızca **hava kalitesi sensörleri** ve **hava kalitesi ölçümleri** veri setlerini analiz eder. Diğer Slovenya veri setlerinin anahtarları tanımlıdır; profilleyici bunları inceleyebilir, agent henüz analizlerinde kullanmaz.

1. DS2 Portal’da erişim bilgilerini alın. Mevcut kurulum notlarındaki yol: **Local Catalog → Consumer → My Acquired Assets → Data Offer → Request Access → Use Saved Agreement → Transfer → Fetch Data**.
2. Her veri setinin endpoint ve token’ını `.env` içine ekleyin:

   ```dotenv
   DATA_MODE=connector
   DS2_AIR_SENSORS_URL=https://YOUR_CONNECTOR/sensors
   DS2_AIR_SENSORS_TOKEN=YOUR_SENSORS_TOKEN
   DS2_AIR_MEASUREMENTS_URL=https://YOUR_CONNECTOR/measurements
   DS2_AIR_MEASUREMENTS_TOKEN=YOUR_MEASUREMENTS_TOKEN
   ```

   Adresler ve token’lar yer tutucudur; portaldan aldığınız gerçek değerleri kullanın.

3. Küçük birer sayfa alarak gerçek veri biçimlerini inceleyin:

   ```bash
   uv run python scripts/profile_datasets.py air_sensors air_measurements
   ```

4. Alanları, sensör eşleşmelerini, birimleri, zaman dilimini, ölçüm sıklığını ve sayfalama davranışını doğrulayın. Gerekirse `app/repository.py` içindeki dönüştürme kurallarını uyarlayın. En yeni tarih için kullanılan ilk/son kayıt yaklaşımının endpoint’in sıralamasıyla uyumunu da kontrol edin.
5. Sunucuyu yeniden başlatıp gerçek veriyle soru sorun. Kaynak panelinde `Connector API` veya önbelleğe alınmış isteklerde `Cached API call` görünmelidir.

Profilleyici çıktıları `.cache/profiles/` altına yazılır. Sample modunda aynı komut gerçek endpoint’leri çağırmaz.

Sensör listesi süreç boyunca bellekte tutulur. Ölçümler tarih aralığıyla istenir; sensör filtresi Python tarafında uygulanır. Connector modunda HTTP cevapları önbelleğe alınır; sample modunda disk önbelleği kapalıdır. Endpoint tarih filtresini desteklemiyorsa `MEASUREMENTS_TIME_FILTER=false` kullanılabilir; sayfa sınırı nedeniyle sonuçların kısmi kalabileceğini kontrol edin.

## Testler

### Otomatik testler

```bash
uv run pytest
```

Testler sample veri, taklit HTTP cevapları ve programlanmış modeller kullanır; çalışan Ollama veya API anahtarı gerektirmez. Normalizasyon, sayfalama, önbellek, hesaplamalar, dönem seçimi, cevap kontrolleri ve FastAPI akışını kapsar.

### Gerçek modelle uçtan uca kontrol

Uygulama bir terminalde çalışırken, başka bir terminalde:

```bash
uv run python scripts/live_eval.py
```

Adres ve rapor dosyasını değiştirmek için:

```bash
uv run python scripts/live_eval.py --url http://localhost:8080 --out .cache/live_eval.json
```

Script gerçek modele dokuz senaryo gönderir: son hafta, önceki hafta, eksik veri, desteklenmeyen sensör ölçümü, boş dönem, PM1, günlük sınır aşımları, sensör listesi ve PM2.5 sınırının geçerlilik dönemi.

Beklenen değerler repodaki **sample veriye** özeldir; `DATA_MODE=sample` ile çalıştırın. Sonunda PASS/FAIL sayısını ve ayrıntılı JSON raporunu inceleyin.

## API

| Endpoint | İşlev |
| --- | --- |
| `GET /` | Sohbet ekranı. |
| `GET /api/health` | Veri modu, model ve yapılandırılmış veri setleri. |
| `POST /api/chat` | Soru gönderme; cevap, `session_id`, `evidence` ve `meta` döndürür. |
| `POST /api/reset` | Verilen `session_id` için sunucudaki konuşma geçmişini sıfırlar. |

Örnek istek:

```bash
curl http://localhost:8080/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"Compare PM10 averages from 2026-11-08 to 2026-11-14."}'
```

Takip sorularında önceki cevaptaki `session_id` değerini istek gövdesine ekleyin. İnteraktif API dokümantasyonu: [http://localhost:8080/docs](http://localhost:8080/docs).

`/api/health` ayarları gösterir; Ollama veya veri endpoint’lerine başarılı bağlantıyı tek başına doğrulamaz. Bunun için bir sohbet isteği çalıştırın.

## Docker ve Marketplace paketi

Bu adım için çalışan Docker ve `zip` komutu gerekir:

```bash
scripts/package.sh 0.1.0
```

Script `linux/amd64` imajı oluşturur ve şu dosyaları üretir:

```text
dist/msairagent-0.1.0.tar
dist/msairagent-chart.zip
```

`deploy/chart/msairagent` içindeki chart, DS2’nin `ds2modulebase4` chart’ını kullanan bir Flux `HelmRelease` tanımlar. Ortam değişkenleri `values.yaml` üzerinden verilir. İmaj etiketi değişirse `templates/msairagentcomponent1.yaml` içindeki `image.tag` değerini de güncelleyin; script bunu otomatik değiştirmez.

Docker imajının ve chart’ın varsayılanları **Connector + Anthropic** içindir. Deploy sırasında endpoint’leri, token’ları, model adını ve API anahtarını ayarlayın. Container içindeki `localhost`, container’ın kendisidir; bilgisayarınızdaki Ollama için o ortamdan ulaşılabilir bir adres gerekir.

Gerçek token ve API anahtarlarını repoya veya public GitHub issue’suna eklemeyin. `.env` Git tarafından yok sayılır.

## Proje yapısı

```text
app/
  agent.py              Agent talimatları, model seçimi ve araç tanımları
  main.py               FastAPI endpoint’leri ve session yönetimi
  tools.py              Agent’ın çağırdığı Python araçları
  analysis.py           Hesaplamalar ve sonuç cümleleri
  answer_check.py       Model cevabının araç sonuçlarıyla kontrolü
  repository.py         Ham verinin normalizasyonu ve dönem seçimi
  connector.py          HTTP, sayfalama ve disk önbelleği
  datasets.py           Veri seti anahtarları ve erişim ayarları
  provenance.py         Kaynak, grafik ve uyarı modelleri
  sample_transport.py   Sample veriyi HTTP cevabı gibi sunan katman
  config.py             Varsayılanlar ve ortam değişkenleri
  static/               Sohbet arayüzü
sample_data/            Sentetik geliştirme verileri
knowledge/              Hava kalitesi referansları ve kaynak açıklamaları
scripts/                Veri üretimi, profilleme, canlı test ve paketleme
tests/                  Otomatik testler
deploy/chart/           Marketplace için DS2 chart’ı
```

## Mevcut kapsam ve sınırlar

- Sensör karşılaştırması dönem ortalamasına göredir. Tek seferlik en yüksek ölçüme göre ayrı sıralama veya seçenekli soru akışı henüz yoktur.
- Bir karşılaştırma en fazla 8 sensör kullanır; açık tarih aralığı yaklaşık iki ayla sınırlıdır.
- Trafik, bisiklet istasyonları ve mahalle geometrileri henüz analiz akışına dahil değildir.
- Sohbetler tarayıcının `localStorage` alanında tutulur. Model bağlamı sunucu belleğindedir; başarılı cevaplarda son 6 kullanıcı turu korunur. Sunucu yeniden başlatılırsa bu bağlam kaybolur.
- Referanslar `knowledge/air_quality_limits.json` içindedir. Mevcut ve 2030 sonrası kurallar ayrılır; WHO değerleri henüz eklenmemiştir. Kaynak: [Avrupa Komisyonu hava kalitesi standartları](https://environment.ec.europa.eu/topics/air/air-quality/eu-air-quality-standards_en).
- Gerçek Connector verisinin biçimi ve erişim davranışı gerçek endpoint’lerle ayrıca doğrulanmalıdır.

## Sık karşılaşılan durumlar

| Durum | Kontrol |
| --- | --- |
| Model bağlantı hatası | Ollama açık mı? `ollama list` içinde seçilen model var mı? `OLLAMA_BASE_URL` doğru mu? |
| `Address already in use` | Başka port seçin: `uv run uvicorn app.main:app --port 8081`. |
| Kaynakta `Sample data` | `DATA_MODE=sample` çalışıyor. Connector ayarlarını tamamlayıp sunucuyu yeniden başlatın. |
| `Computed facts shown` | Model cevabı kontrolleri geçemedi; araçların hesapladığı sonuçlar gösteriliyor. Kaynak panelindeki kontrolleri inceleyin. |
| Connector 401 / 403 | Token’ın ilgili veri setine ait ve geçerli olduğunu, ayrıca `AUTH_SCHEME` ayarını kontrol edin. |
| Seçilen tarihte veri yok | Sample veri 1–21 Kasım 2026 ile sınırlıdır. Boş dönem, sıfır kirlilik anlamına gelmez. |
