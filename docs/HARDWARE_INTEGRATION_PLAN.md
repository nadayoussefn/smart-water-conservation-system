# Donanım Entegrasyonu Planı

Branch: `hardware-integration` · Son güncelleme: 2026-12-19

Bu belge, mevcut Flask + MySQL + Docker + ESP32 backend'inin güncel fiziksel
düzeneğe uyarlanma planıdır. Her faz bitince testler çalıştırılır, sonuç
raporlanır ve bir sonraki faz için onay beklenir.

## 1. Düzenek (kesinleşen)

```
[10 L düz damacana] → [AW500S pompa] → [Basınç] → ana hat
                                          ├─ 1. çıkış → [Akış-1, YF-S201] → normal musluk
                                          ├─ 2. çıkış → kaçak musluğu (sensörsüz)
                                          └─ hat devam → [Akış-2, YF-S201] → depo (dönüş hattı, hep açık)
```

| Parça | Bilgi |
|---|---|
| ESP32-WROOM-32U | Harici antenli |
| YF-S201 × 2 | 1–30 L/dk, darbe çıkışı (~450 darbe/L, kalibre edilecek) |
| DN10 basınç sensörü | 5 V besleme, 0,5–4,5 V çıkış, 0–1,2 MPa (0–12 bar) |
| AW500S pompa | 24 V, 920 mA, 22 W, **2 telli (+/−)** → sadece aç/kapa |
| Depo | 10 L düz damacana |
| Load cell (Senaryo B, **kesinleşti: 2026-12-23**) | Damacananın altında; genelde HX711 yükselteç kartıyla okunur. Kapasite ≥ 20 kg önerilir (10 kg su + damacana + pay) |

AW500S datasheet eğrisi (yaklaşık, grafikten okunmuştur):

| Basma yüksekliği | 0 m | 1 m | 2 m | 3 m | 4 m | 5,2 m |
|---|---|---|---|---|---|---|
| Debi (L/dk) | 13,3 | 10,3 | ~8,0 | ~6,3 | ~3,3 | 0 |
| Basınç (bar, ≈) | 0 | 0,10 | 0,20 | 0,29 | 0,39 | 0,51 |

Sonuç: sensör çıkışı en fazla ~0,67 V olur. Gerilim bölücü kullanılmaz,
ESP32 ADC 0 dB zayıflatmada okunur (çözünürlük ~5 kat artar), giriş seri
direnç + 3,3 V kıskaç diyotla korunur.

## 2. Kararlar

| Konu | Karar |
|---|---|
| Pompa kontrolü | Sabit 24 V'ta AÇ/KAPA. Hız kontrolü yok (2 telli pompa) |
| Pompa sürücüsü | **Röle modülü** (karar: 2026-12-22; önceki öneri MOSFET'ti). 5 V bobinli, COM/NO bağlantısı + flyback diyot. Tetik yönü firmware'de `PUMP_RELAY` ile ayarlanır. |
| Bağlantı ve pin planı | Claude belirler (aşağıda) |
| Musluk/kaçak suyunun gideceği yer | Henüz karar yok → cihaz ayarı: `tank` / `container` / `unknown` |
| Depo seviyesi | **İki senaryo birlikte hazırlanır**, ikisi de baştan çalışır: A = tahmin (load cell yok), B = load cell ile ölçüm. Cihaz ayarı `tank_level_source`: `estimate` / `load_cell`. Kesinleşince iptal olan yorum satırına alınır |
| Firmware | Claude günceller |
| Kullanılamayan özellikler (ıslaklık sensörü, vana) | **Silinmez, yorum satırına alınır.** Veritabanı kolonları ve tabloları silinmez. Nihai karar Faz 8'de |
| Donanım gerektirmeyen özellikler | Korunur (kullanıcı, çoklu cihaz, e-posta, raporlar, gece akışı) |
| Kaçak miktarı doğruluk hedefi | Henüz yok; ölçülen doğruluk raporlanacak |

### Pin planı

| Görev | GPIO | Not |
|---|---|---|
| Akış-1 (musluk) | 27 | Kesme girişi; 5 V sinyal ise 10k/20k bölücü |
| Akış-2 (dönüş) | 26 | Kesme girişi; aynı not |
| Basınç | 34 | ADC1 (WiFi ile çalışır), 0 dB, bölücüsüz, kıskaç korumalı |
| Pompa rölesi | 25 | Reset sırasında pin boşta → röle bırakık, pompa kapalı. HIGH / LOW tetik modüle göre ayarlanır |
| Load cell HX711 DT (Senaryo B) | 32 | Veri |
| Load cell HX711 SCK (Senaryo B) | 33 | Saat |

### Depo seviyesi senaryoları

| | Senaryo A — Tahmin | Senaryo B — Load cell |
|---|---|---|
| Depodaki su | Başlangıç hacmi − çıkan su (hesap) | Ağırlıktan doğrudan ölçülür (1 g ≈ 1 mL) |
| Susuz çalışma koruması | Basınç + iki akış ~0 ve tahmini seviye | Yukarıdakiler + gerçek seviye |
| Kaçak ölçümü (su kaplara gidiyorsa) | Sadece basınç/akış hesabı | Ek olarak doğrudan: dönüş hattı depoya döndüğü için depodaki azalma hızı = musluk + kaçak → `q_kaçak = azalma hızı − q_musluk` |
| Su depoya dönüyorsa | Seviye sabit, sorun yok | Seviye sabit kalır; ağırlık kaçak bilgisi vermez, sadece seviye gösterir |
| Dikkat | Hesap hatası zamanla birikir | Pompa titreşimi ve su çalkantısı (ortalama gerekir), hortumların damacanaya bindirdiği kuvvet, dara ve bilinen ağırlıkla kalibrasyon |

Not: Senaryo B'nin en büyük faydası, musluk/kaçak suyu **ayrı kaplara** gittiğinde ortaya çıkar.

### Kaçak tahmini fikri

```
Q_kaçak ≈ Q_beklenen − q_musluk − q_dönüş
```

- A kademesi: `Q_beklenen` sabit taban (musluk kapalıyken tespit).
- B kademesi: `Q_beklenen = f(basınç)`, kaçak musluğu kapalıyken
  `q_musluk + q_dönüş` ölçülerek düzenekten öğrenilir (datasheet eğrisi başlangıç).

## 3. Fazlar

| Faz | İçerik | Donanım gerekli mi? |
|---|---|---|
| 0 ✅ | Ortam, Docker, 36/36 test, healthcheck düzeltmesi | Hayır |
| 1 | Veri modeli + veri silmeyen migration | Hayır |
| 2 | Cihaz API'si ve veri işleme (iki akış, pompa durumu) | Hayır |
| 3 | Pompa kontrolü ve güvenlik özellikleri | Hayır |
| 4 | Fiziksel simülatör + firmware + bağlantı şeması | Firmware testi için evet |
| 5 | Kalibrasyon | Evet |
| 6 | Kaçak algoritması (ayrı onay) | Kalibrasyon verisi |
| 7 | Rapor/dashboard API'leri + frontend ekibine sözleşme | Hayır |
| 8 | Uçtan uca test, yorum satırlarına nihai karar, dokümantasyon | Evet |

### Faz 1 — Veri modeli ve migration

- `Reading` tablosuna yeni kolonlar: `return_flow_lpm`, `return_volume_l`, `pump_state`,
  ileride doldurulacak `leak_flow_est_lpm` ve `leak_volume_est_l` (boş olabilir).
- **Uygulamada:** musluk akışı için ayrı `tap_flow_lpm` kolonu açılmadı; mevcut `flow_rate`
  kolonu musluk akışı, `volume_liters` musluk hacmi olarak kullanılıyor (frontend uyumluluğu).
  API okumalarda ikisini de (`flow_rate` ve `tap_flow_lpm`) aynı değerle döndürüyor;
  cihaz `tap_flow_lpm` / `tap_volume_l` ya da eski adları gönderebilir.
- `leak_sensor` kolonu veritabanında kalır. Modelde kullanılmaz olarak işaretlenir
  ama silinmez: kolon `NOT NULL` olduğu için modelden tamamen kaldırılırsa
  MySQL'e kayıt eklenemez.
- `Device` tablosuna: `pump_state`, `auto_pump_stop`, `water_destination`,
  `tank_capacity_l` (10), `tank_level_source` (`estimate` / `load_cell`), kuru çalışma eşikleri.
- `Reading` tablosuna ayrıca: `tank_weight_g` (Senaryo B, boş olabilir) ve
  `tank_volume_l` (ölçülen veya tahmini depo hacmi).
- Yeni `pump_commands` tablosu (ON/OFF). `valve_commands` tablosu dokunulmadan kalır.
- `migrations/001_hardware_integration.sql`: sadece `ADD COLUMN` / `CREATE TABLE`,
  `DROP` yok. Önce veritabanının kopyası üzerinde denenir. `schema.sql` yeni kurulumlar için güncellenir.
- Testler güncellenir.

### Faz 2 — Cihaz API'si ve veri işleme

- Yeni payload: `tap_flow_lpm`, `return_flow_lpm`, `pressure`, `tap_volume_l`,
  `return_volume_l`, `pump_state`, `tank_weight_g` (isteğe bağlı, Senaryo B), `rssi`, `firmware`.
- Tüketim sadece musluk akışından hesaplanır; dönüş hattı tüketim sayılmaz.
- `leak_sensor` doğrulaması ve `WATER_DETECTED` kuralı yorum satırına alınır.
- Mevcut kurallar yeniden yazılmaz. Sadece musluk akışıyla beslenir; düzeneğe
  uymayanlar (ör. 1 bar alt basınç) kalibrasyona kadar ayardan kapalı başlar.

### Faz 3 — Pompa kontrolü

- `services/pump.py`: ON/OFF kuyruğu, teslim, onay (`valve.py` yorum satırına alınır).
- `POST /api/devices/<id>/pump`, `GET /api/devices/<id>/pump-commands`.
  Okuma yanıtındaki komut pompa komutu olur.
- Otomatik durdurma: kritik bulguda pompa durur; yeniden başlatma elle yapılır.
- Çalışma doğrulaması: AÇ sonrası basınç yükselmezse / KAPA sonrası düşmezse alarm.
- Kuru çalışma / tıkanma koruması: pompa açık, basınç ve iki akış N saniye ~0 → durdur + alarm.
- `water_destination = container` ise kalan su tahmini ve düşük seviyede durdurma.
- Çalışma süresi ve enerji (22 W) kaydı.
- Yukarıdakiler aynen kalır. **Senaryo B eki** (`tank_level_source = load_cell`):
  - Depo seviyesi tahmin yerine ağırlıktan okunur; düşük seviyede pompa durur.
  - Load cell verisi yoksa veya bozuksa otomatik olarak Senaryo A'ya (tahmin) dönülür ve uyarı verilir.
  - İki kaynak birlikte varsa birbirini kontrol eder (tahmin ile ölçüm çok ayrışırsa uyarı).

### Faz 4 — Simülatör, firmware ve bağlantı şeması

- `tools/simulate_esp32.py`: datasheet pompa eğrisi, dönüş hattı, iki musluk ve
  10 L düz damacana ile fiziksel model; isteğe bağlı sahte load cell
  (`--load-cell`). Senaryolar: normal, musluk kullanımı, kaçak,
  musluk + kaçak, kuru çalışma, pompa arızası, load cell arızası.
- Firmware: iki kesme girişi, basınç için 0 dB + çoklu örnek ortalaması + sıfır
  kalibrasyonu, pompa çıkışı (`PUMP_ACTIVE_HIGH`), yerel güvenlik (sunucuya
  ulaşılamazken kuru çalışmada pompayı durdurma), yeni payload ve komutlar.
  Load cell `HAS_LOAD_CELL` ayarıyla açılır/kapanır (HX711, çoklu örnek ortalaması, dara).
- Firmware 2.2.0 (2026-12-23): https sunucu desteği ve ayrı ağ görevi (sunucu cevap vermese de koruma,
  ölçüm ve ekran çalışır).
- Firmware 2.1.0 (2026-12-23): load cell varsayılan açık, 20x4 I2C ekran (GPIO21/22), röle yönü
  `PUMP_RELAY`, WiFi ve anahtar `secrets.h` içinde. Karta henüz yüklenmedi.
- `docs/WIRING.md`: pin tablosu, röle/diyot/besleme, akış sinyali bölücüsü, basınç koruması.

**Faz 4 bulgusu (simülasyon):** musluk açılınca basınç ~%40 düşüyor (0.25 → 0.15 bar),
kaçak musluğu ise ~%20. Değiştirilmemiş `PRESSURE_DROP` kuralı (%30, kritik) normal musluk
kullanımını kaçak sanıp pompayı durduruyor ve kaçağı hiç görmüyor. **(Faz 6'da çözüldü.)**

### Faz 5 — Kalibrasyon (gerçek düzenek)

- Basınç sıfır noktası (pompa kapalı).
- YF-S201 darbe/litre: ölçekli kapla iki sensör ayrı ayrı.
- Pompa eğrisi: her şey kapalı + normal musluk farklı açıklıklarda, kaçak kapalı →
  `(basınç, q_musluk + q_dönüş)` noktaları.
- Kayıt aracı ve `pump_curve_points` verisi.
- Senaryo B: load cell darası (boş damacana) ve bilinen ağırlıkla kalibrasyon;
  pompa çalışırken titreşim/çalkantı gürültüsünün ölçülmesi.

### Faz 6 — Kaçak algoritması (onay: 2026-12-23, yazıldı; gerçek düzenekte denenmedi)

**Karar (2026-12-23):** musluk ve kaçak suyu ayrı kaba gider, depoya sadece dönüş hattı döner. Load cell miktarı
ölçer, pompa eğrisi hızlı tepki verir; erken durdurma için ikisi birbirini doğrular.

**Uygulanan** (`app/services/leak_estimate.py`): `kaçak = f(basınç) − musluk − dönüş` (B kademesi) ve su ayrı
kaba gidiyorsa load cell (C kademesi). A kademesi (sabit taban) yazılmadı: baştan beri olan bir kaçağı normal
sayardı. f, kaçak musluğu kapalıyken `tools/calibrate_leak.py` ile ölçülür.
Simülasyon sonuçları `tests/test_leak_estimate.py` içinde. Kalan: gerçek kalibrasyon ve kaba su alarak doğrulama.

Planlanan:

- A kademesi (sabit taban) ve B kademesi (`f(basınç)`).
- Senaryo B + su kaplara gidiyorsa C kademesi: depodaki azalma hızından doğrudan
  kaçak (`q_kaçak = azalma hızı − q_musluk`); A/B kademelerini doğrulamak için de kullanılır.
- Ölü bant, hareketli ortalama, musluk açılıp kapanırken geçici durum filtresi.
- Kaçak debisi ve hacmi tahmini.
- Doğrulama: kaçak suyu ölçekli kaba alınıp tahminle karşılaştırılır;
  etiketli senaryo testi.

### Faz 7 — Raporlar ve frontend sözleşmesi

- Musluk/dönüş ayrı serileri, kaçak tahmini serisi, pompa çalışma süresi/enerji,
  depo seviyesi (ölçülen veya tahmini, hangisi olduğu belirtilerek).
- `FRONTEND_GUIDE.md` ve `README.md` güncellemesi; değişen API'ler frontend ekibine bildirilir.

### Faz 8 — Kapanış

- Gerçek düzenekle uçtan uca test, Docker ile tam çalıştırma, bütün testler.
- Yorum satırındaki kodlar ve kullanılmayan kolonlar için nihai karar (onay ile).
- Depo senaryosu kesinleşince iptal olan (A veya B) yorum satırına alınır.

## 4. Açık konular

- Röle modülünün modeli ve tetik yönü (sadece `PUMP_RELAY` ayarını etkiler).
- Musluk ve kaçak suyunun nereye gideceği.
- Kaçak miktarı doğruluk hedefi.
- YF-S201 sinyal çıkış seviyesinin ölçülmesi (5 V ise bölücü gerekir).
- Load cell kullanılıp kullanılmayacağı (Senaryo A/B); kullanılırsa modeli, kapasitesi ve yükselteç kartı.
- Damacananın boş ağırlığı ve pompanın damacanaya göre konumu (emiş hortumu).
