# Bağlantı şeması ve kurulum — test düzeneği (firmware 2.x)

Yazılım: `esp32/smart_water_node/smart_water_node.ino`
Simülatör (donanımsız deneme): `tools/simulate_esp32.py`

> **Kesin olmayan bilgiler** ⚠ ile işaretli. Bunlar parça elinize geçince ölçülerek
> doğrulanmalı; yazılımda ilgili ayar hazır.

## 1. Su hattı

```
 10 L düz damacana ──► AW500S pompa ──► basınç sensörü ──┬──► akış sensörü 1 ──► MUSLUK
        ▲                                                │
        │                                                ├──► KAÇAK MUSLUĞU (sensörsüz)
        │                                                │
        └──────────── akış sensörü 2 (dönüş, hep açık) ◄─┘
```

- Basınç sensörü pompa çıkışına, ilk ayrımdan **önce** takılır.
- Akış sensörlerindeki ok, suyun aktığı yönü göstermeli.
- Dönüş hattı her zaman açık kalır; pompa kapalı bir hatta basmaz (pompayı korur).
- Musluk ve kaçak suyunun nereye gittiği henüz belli değil. Sunucu ayarı `water_destination`:
  `tank` (damacanaya geri döner), `container` (ayrı kaba gider) veya `unknown`.

## 2. Elektrik bağlantıları

| Parça | Parça ucu | Bağlandığı yer | Not |
|---|---|---|---|
| ESP32 | 5V / VIN, GND | 5 V besleme | USB veya 24→5 V düşürücü |
| Akış sensörü 1 (musluk) | kırmızı / siyah / sarı | 5 V / GND / **GPIO27** | sinyal **seviye dönüştürücüden** geçer, bkz. 2.1 |
| Akış sensörü 2 (dönüş) | kırmızı / siyah / sarı | 5 V / GND / **GPIO26** | sinyal **seviye dönüştürücüden** geçer, bkz. 2.1 |
| Basınç sensörü | kırmızı / siyah / sarı | 5 V / GND / **GPIO34** | 10 kΩ seri direnç ile, bkz. 2.2 |
| Pompa sürücüsü (MOSFET modülü) | IN (SIG) / GND | **GPIO25** / GND | IN ile GND arasına **10 kΩ**, bkz. 2.3 |
| Pompa | + / − | sürücünün çıkışı ve 24 V | arasına flyback diyot |
| HX711 (isteğe bağlı) | VCC / GND / DT / SCK | 3.3 V / GND / **GPIO32** / **GPIO33** | yalnızca Senaryo B |
| Load cell (isteğe bağlı) | E+ E− A+ A− | HX711 | kablo renkleri modele göre değişir ⚠ |

**Tüm GND'ler ortak olmalı** (24 V güç kaynağının eksisi, 5 V beslemenin eksisi, ESP32 GND).
Ama nasıl birleştirildikleri önemli, bkz. 2.6 (yıldız bağlantı).

Kart varsayımı: klasik **ESP32 (ESP32-WROOM-32 / DevKit, 30 veya 38 pin)**. Kullanılan
pinlerin hepsi iki kart türünde de var. ESP32-S3, ESP32-C3 gibi başka bir kart kullanılırsa
pin planı yeniden yapılmalı (C3'te GPIO25 ve sonrası yok).

### Pinler neden bunlar? (kontrol: 2026-12-19)

| Pin | Görev | Kontrol |
|---|---|---|
| GPIO27 | akış 1 | Açılışı etkilemez, iç pull-up var, kesme (interrupt) destekler ✓ |
| GPIO26 | akış 2 | Aynı ✓ |
| GPIO34 | basınç | ADC1: WiFi açıkken de okunur (ADC2 okunamaz). Sadece giriş, iç pull-up yok; analog için sorun değil ✓ |
| GPIO25 | pompa | Açılışı etkilemez; açılışta açılış sinyali (PWM) de vermez. Ancak reset ile `setup()` arasında ~0,3–1 s **boşta (floating)** kalır, bu yüzden 10 kΩ GND direnci şart (2.3) ⚠ |
| GPIO32 / 33 | HX711 | Kartta 32 kHz kristal yoksa normal pin (DevKit'lerde yok). Açılışta boşta kalan SCK HX711'i sadece uyutur, zararsız ✓ |

Kullanılmayan, kaçınılması gerekenler:
- **0, 2, 5, 12, 15:** açılış modunu belirler. 12 açılışta HIGH olursa kart açılmaz.
- **6–11:** flaş belleğe bağlı.
- **1, 3:** USB seri port.
- **36, 39:** WiFi ile parazit bilinen girişler.

İleride kullanmak için boş, güvenli pinler: 4, 13, 14, 16, 17, 18, 19, 21, 22, 23 (dijital)
ve 35 (sadece giriş, ADC1).

### 2.1 Akış sensörü sinyali — sarı kablo ESP32'ye doğrudan bağlanmaz!
YF-S201'in çalışma gerilimi 5–18 V (en az 4,5 V). Datasheet'e göre 5 V beslemede sinyal
**HIGH seviyesi 4,5–4,7 V'un üstünde**, LOW seviyesi 0,5 V'un altında. ESP32 pinleri en fazla
3,3 V'a (mutlak sınır 3,6 V) dayanır, yani sinyalin gerilimi düşürülmeli.

**Önerilen: 4 kanallı BSS138 seviye dönüştürücü modülü** (tek modül iki sensöre yeter):
- `HV` → 5 V, `LV` → 3.3 V, iki `GND` → GND.
- Sarı kablo (akış 1) → `HV1`, `LV1` → GPIO27.
- Sarı kablo (akış 2) → `HV2`, `LV2` → GPIO26.

Sensörün çıkış yapısı (içinde pull-up dirençli mi, doğrudan sürmeli mi) datasheet'te
yazmıyor. Seviye dönüştürücü iki durumda da doğru çalışır.

**Parçasız alternatif: gerilim bölücü** (sarı uç → 10 kΩ → GPIO; GPIO → 20 kΩ → GND):
- Sensör çıkışı doğrudan sürmeliyse pinde ~3,3 V olur ✓.
- Sensörün içinde ~10 kΩ pull-up varsa pindeki HIGH ~2,5–2,6 V'a iner. ESP32'nin
  "HIGH" sayma eşiği ~2,5 V olduğundan bu sınırda kalır ve darbe kaçırılabilir ⚠.
- Bölücü kullanılırsa kontrol edin: turbini elle yavaşça çevirirken GPIO ile GND arası
  multimetrede **2,8–3,3 V (HIGH)** ve **0,5 V altı (LOW)** arasında gidip gelmeli.

Yazılım iki bağlantıyla da çalışır (`INPUT_PULLUP` + düşen kenar sayımı). Sinyal kablolarını
pompa ve 24 V kablolarından uzak ve kısa tutun.

### 2.2 Basınç sensörü
- Sensör 0.5–4.5 V aralığında, 0–1.2 MPa (0–12 bar) ölçüyor. Bu pompa en fazla ~0.5 bar
  bastığı için çıkış ~**0.67 V'u geçmez**.
- Bu yüzden gerilim bölücü yok. ESP32 en hassas aralıkta (0 dB, ~0–0.95 V) okuyor; çözünürlük
  böylece ~4 kat daha iyi.
- **Koruma:** sensör ucu → **10 kΩ seri direnç** → GPIO34; GPIO34 ile GND arasına **100 nF**
  kondansatör. Bir arızada sensör 5 V'a yakın verse bile direnç akımı sınırlar.
  İsterseniz GPIO34'ten 3.3 V'a Schottky diyot (BAT85 gibi) ekleyin.
- Bölücü kullanmak isterseniz (ör. 10 k / 20 k) yazılımda `PRESSURE_DIVIDER_RATIO = 1.5`
  yapın ve `ADC_0db` yerine `ADC_11db` kullanın.
- Açılışta pompa kapalıyken sensörün sıfır gerilimi ölçülür (0.40–0.60 V arasında değilse 0.5 V varsayılır).
- **0 dB'de ESP32'nin doğru ölçtüğü aralık ~0,10–0,95 V** (Espressif). Sinyal 0,5–0,67 V
  olduğu için ortada kalıyor ✓. Basınç ~1,3 barı geçerse (daha güçlü bir pompa) okuma
  tavana vurur; o durumda bölücü + `ADC_11db` kullanılmalı.
- **Besleme gerilimi:** bu tip sensörlerin çıkışı çoğunlukla besleme gerilimiyle orantılıdır ⚠.
  ESP32 kartının USB'den beslenen 5V/VIN pini diyot yüzünden ~4,7 V verebilir; bu, ölçümde
  ~%6 hata demek. Sensörü düzgün bir 5 V'tan (24→5 V düşürücü) besleyin ya da Faz 5
  kalibrasyonunu sensörün son bağlantısıyla yapın.
- **Kablo koparsa** pin boşta kalır ve okuma rastgele olur. Pompa çalışırken basınç 0 görünür.
  Akışlar devam ettiği için bu susuz çalışma sayılmaz ve pompa durmaz; sunucuda sensör arızası
  tespiti henüz yok (Faz 6/8'de ele alınabilir).

### 2.3 Pompa sürücüsü ⚠ (parça henüz kesin değil)
Önerilen: **optokuplörlü çift MOSFET modülü** (AOD4184 / D4184), en az 24 V ve 2 A.
- `24 V +` → pompa `+`. Pompa `−` → modülün `OUT−` (veya `DRAIN`) ucu. Modülün güç girişine
  `24 V +` ve `24 V −`.
- **Flyback diyot** pompanın iki ucu arasına, ters yönde: katot (çizgili taraf) `+`'ya.
  Örnek: 1N5819 / SS34. Modülde diyot varsa ek diyot gerekmez.
- Modül girişi: `IN/SIG` → GPIO25, `GND` → ESP32 GND.
- Yazılım: `PUMP_ACTIVE_HIGH = true` (HIGH = pompa açık). Modülünüz tersine çalışıyorsa
  `false` yapın.
- `setup()` başlar başlamaz pin "kapalı" konuma alınır (`PUMP_ON_AT_BOOT = false`). Ama
  reset ile `setup()` arasında (~0,3–1 s) GPIO25 boşta kalır. Opto'suz MOSFET modüllerinde boşta
  kalan kapı (gate) pompayı yarım açabilir. Bu yüzden **IN ile GND arasına 10 kΩ direnç
  şart.** Modülde zaten varsa da ek direnç zarar vermez.
- `PUMP_ACTIVE_HIGH = false` (ters çalışan modül) seçilirse direnç GND'ye değil 3.3 V'a
  bağlanmalı.
- Modül alırken girişin **3.3 V ile tetiklenebildiğine** bakın (ör. "3–20 V trigger"). AOD4184'ün
  açılma eşiği ~1,9 V; 3.3 V ile 1 A için yeterli.

### 2.4 Güç
- Pompa: 24 V, 920 mA (datasheet). Güç kaynağı en az **24 V 2 A** olmalı (kalkış akımı için pay).
- ESP32 ve sensörler: 5 V. USB ya da 24→5 V düşürücü (LM2596 / MP1584 gibi, en az 1 A).
- Sensörlerin 5 V'u ile ESP32'nin 5 V'u aynı kaynaktan gelebilir.
- Pompa kalkarken 24 V hattı anlık düşebilir. Sürücünün yanına 24 V'a **470 µF** kondansatör
  koyun. 5 V düşerse ESP32 yeniden başlar; açılışta pompa kapalı kalır (güvenli taraf).

### 2.6 Topraklama (GND) — basınç ölçümü için önemli
Basınç sinyali 0,5 bar için sadece ~0,17 V değişiyor: **1 mV ≈ 0,003 bar.** Pompanın ~1 A'lik
akımı ESP32'nin GND kablosundan geçerse, kablo direncindeki küçük düşüş bile (0,05 Ω × 1 A =
50 mV ≈ 0,15 bar) pompa açıkken basıncı yanlış gösterir.
- Pompanın akım yolu (24 V + → pompa → sürücü → 24 V −) kendi kalın kablolarıyla **doğrudan
  güç kaynağına** dönmeli.
- ESP32 GND'si güç kaynağının eksisine **tek bir noktadan** bağlanmalı (yıldız bağlantı).
- Basınç sensörünün GND kablosu ESP32'nin GND pinine, GPIO34'ün yakınına gelmeli.
- Optokuplörlü modül, sürücü tarafını ESP32'den ayırdığı için burada da avantajlı.

### 2.5 Load cell — Senaryo B ⚠ (isteğe bağlı)
- Dolu damacana ~10.5 kg (10 L su + boş damacana ⚠). Üstüne bir de platform gelir.
  **20 kg'lık** tek bar load cell uygun olur ⚠.
- HX711 3.3 V ile beslenir, böylece DT ucunun gerilimi ESP32 ile uyumlu olur.
- Yazılımda `#define HAS_LOAD_CELL 1` yapın ve "HX711" (Bogdan Necula) kütüphanesini kurun.

## 3. İlk çalıştırma ve kalibrasyon

1. Yazılımdaki WiFi bilgilerini, `SERVER` adresini ve `API_KEY` değerini girin. Anahtar
   `POST /api/devices` isteğinin yanıtında gelir.
2. Kartı yükleyin ve Serial Monitor'ü 115200 hızında açın. Önce
   `Pressure zero: 0.5xx V` satırını görmelisiniz.
3. Pompayı uygulamadan açın (`POST /api/devices/<id>/pump {"action":"ON"}`). Musluklar
   kapalıyken basınç ~0.2–0.3 bar, dönüş akışı ~5–8 L/dk civarında olmalı (simülatörün tahmini ⚠).
4. **Akış sensörü kalibrasyonu (Faz 5):** musluktan ölçülü bir kaba tam 1 L doldurun. Serial
   çıktısından toplam sayımı not edin ve `PULSES_PER_L_1` değerini ona göre düzeltin. Dönüş
   sensörü (`PULSES_PER_L_2`) için de aynısını yapın.
5. **Load cell kalibrasyonu (Senaryo B):** Serial Monitor'e komut yazın:
   - `t`: dara alır. Teraziyi boşken (ya da boş damacana üstündeyken) gönderin.
   - `c 2000`: üstüne bilinen bir ağırlık (ör. 2000 g) koyup gönderin.
   - `p`: o anki ağırlığı yazdırır.

   Değerler kartın kalıcı belleğinde saklanır.
   Sunucuda `tank_empty_weight_g` ayarı:
   - Dara boş terazide alındıysa: boş damacananın ağırlığı.
   - Dara boş damacana üstündeyken alındıysa: **0**.
6. **Depo seviyesi kaynağı:**
   - Senaryo A (tahmin): `tank_level_source = estimate`. Depoyu doldurunca uygulamadan
     `POST /api/devices/<id>/tank {"volume_l": 10}` gönderin.
   - Senaryo B (load cell): `tank_level_source = load_cell`.

## 4. Korumalar

| Durum | Kim fark eder | Ne olur |
|---|---|---|
| Pompa açık, basınç ve akış yok (6 s) | **Kart** (sunucu olmasa da) | Pompa durur; sunucuya `local_stop_reason: DRY_RUN` gider |
| Aynı durum | Sunucu (`PUMP_NO_PRESSURE`) | Kritik alarm + KAPAT komutu |
| Depo `tank_min_l` altında | Sunucu (`TANK_LOW`) | Kritik alarm + KAPAT (seviye biliniyorsa) |
| Kritik kaçak bulgusu | Sunucu | `auto_pump_stop` açıksa KAPAT |
| Pompa "kapalı" ama basınç var | Sunucu (`PUMP_NOT_STOPPED`) | Uyarı |
| Load cell okunamıyor | Sunucu (`LOAD_CELL_FAULT`) | Uyarı; tahmine geçilir |

Pompa **hiçbir zaman kendiliğinden açılmaz**; açmak için uygulamadan komut gerekir.

## 5. Bilinen sınır (Faz 6'ya kadar)
Simülasyona göre musluk açılınca basınç ~%40 düşüyor (0.25 → 0.15 bar). Mevcut (değiştirilmemiş)
`PRESSURE_DROP` kuralı bunu kaçak sanıp pompayı durdurur. Faz 6'ya kadar geçici çözüm: cihaz
ayarlarında `pressure_drop_percent` değerini 60 yapın. Bu durumda kaçak musluğu (~%20 düşüş)
mevcut kurallarla zaten fark edilmiyor; kaçak tahmini Faz 6'nın işi.
