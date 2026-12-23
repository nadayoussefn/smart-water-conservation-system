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
- **Musluk ve kaçak suyu ayrı bir kaba gider** (karar: 2026-12-23), sadece dönüş hattı depoya döner. Kap en az
  10 L olmalı ve **teraziye değmemeli**. Sunucu ayarı `water_destination = container`;
  `tools/register_device.py` bunu ve `tank_level_source = load_cell` ayarını kendisi yapar.
- Depo hızlı boşalır: musluk tam açıkken yaklaşık 2 dakikada. 1,5 L altında pompa kendiliğinden durur;
  kaptaki suyu depoya geri döküp devam edin.

## 2. Elektrik bağlantıları

| Parça | Parça ucu | Bağlandığı yer | Not |
|---|---|---|---|
| ESP32 | 5V / VIN, GND | 5 V besleme | USB veya 24→5 V düşürücü |
| Akış sensörü 1 (musluk) | kırmızı / siyah / sarı | 5 V / GND / **GPIO27** | sinyal **direnç bölücüden** geçer, bkz. 2.1 |
| Akış sensörü 2 (dönüş) | kırmızı / siyah / sarı | 5 V / GND / **GPIO26** | sinyal **direnç bölücüden** geçer, bkz. 2.1 |
| Basınç sensörü | kırmızı / siyah / sarı | 5 V / **ESP32 GND** / **GPIO34** | 10 kΩ seri direnç ile, bkz. 2.2 |
| Röle modülü (5 V bobinli) | VCC / GND / IN | 5 V / GND / **GPIO25** | IN'e direnç takılmaz, bkz. 2.3 |
| Pompa | + / − | rölenin **NO** klemensi / GND yıldız noktası | uçları arasına flyback diyot |
| LCD ekran 20x4 I2C | GND / VCC / SDA / SCL | GND / 5 V / **GPIO21** / **GPIO22** | SDA ve SCL'den GND'ye 10 kΩ, bkz. 2.7 |
| HX711 | VCC / GND / DT / SCK | 3.3 V / GND / **GPIO32** / **GPIO33** | karar: load cell kullanılacak (2026-12-23) |
| Load cell (20 kg) | E+ E− A+ A− | HX711 | kablo renkleri modele göre değişir ⚠ |

**Tüm GND'ler ortak olmalı** (24 V güç kaynağının eksisi, 5 V beslemenin eksisi, ESP32 GND).
Ama nasıl birleştirildikleri önemli, bkz. 2.6 (yıldız bağlantı).

Kart: **ESP-32U modüllü, 38 pinli klasik ESP32** (fotoğraftan doğrulandı, 2026-12-22). Pin planı bu karta uyuyor.
- **Modülün anteni yok.** 2,4 GHz, IPEX / U.FL uçlu harici anten takılmalı.
- USB aşağıdayken sol sıra (yukarıdan): 3V3, EN, VP, VN, **34**, 35, **32**, **33**, **25**, **26**, **27**, 14, 12, **GND**, 13, D2, D3, CMD, **5V**.
- Sağ sıra: **GND**, 23, 22, TX, RX, 21, **GND**, 19, 18, 5, 17, 16, 4, 0, 2, 15, D1, D0, CLK.
- 5V'un yanındaki pin **CMD** (GPIO11, flaş belleğe bağlı); baskısı GND'ye benziyor. GND'ye bağlanırsa kart açılmaz.

### Pinler neden bunlar? (kontrol: 2026-12-23)

| Pin | Görev | Kontrol |
|---|---|---|
| GPIO27 | akış 1 | Açılışı etkilemez, iç pull-up var, kesme (interrupt) destekler ✓ |
| GPIO26 | akış 2 | Aynı ✓ |
| GPIO34 | basınç | ADC1: WiFi açıkken de okunur (ADC2 okunamaz). Sadece giriş, iç pull-up yok; analog için sorun değil ✓ |
| GPIO25 | pompa | Açılışı etkilemez; açılışta açılış sinyali (PWM) de vermez. Ancak reset ile `setup()` arasında ~0,3–1 s **boşta (floating)** kalır; röle modülü boşta bırakık kaldığı için direnç gerekmez (2.3) ✓ |
| GPIO21 / 22 | LCD (I2C SDA / SCL) | Kartın varsayılan I2C pinleri, açılışı etkilemez ✓ |
| GPIO32 / 33 | HX711 | Kartta 32 kHz kristal yoksa normal pin (DevKit'lerde yok). Açılışta boşta kalan SCK HX711'i sadece uyutur, zararsız ✓ |

Kullanılmayan, kaçınılması gerekenler:
- **0, 2, 5, 12, 15:** açılış modunu belirler. 12 açılışta HIGH olursa kart açılmaz.
- **6–11:** flaş belleğe bağlı.
- **1, 3:** USB seri port.
- **36, 39:** WiFi ile parazit bilinen girişler.

İleride kullanmak için boş, güvenli pinler: 4, 13, 14, 16, 17, 18, 19, 23 (dijital)
ve 35 (sadece giriş, ADC1).

### 2.1 Akış sensörü sinyali — sarı kablo ESP32'ye doğrudan bağlanmaz!
YF-S201'in çalışma gerilimi 5–18 V (en az 4,5 V). Datasheet'e göre 5 V beslemede sinyal
**HIGH seviyesi 4,5–4,7 V'un üstünde**, LOW seviyesi 0,5 V'un altında. ESP32 pinleri en fazla
3,3 V'a (mutlak sınır 3,6 V) dayanır, yani sinyalin gerilimi düşürülmeli.

**Kullanılan yöntem: dirençli gerilim bölücü.** Her sensör için üç adet 10 kΩ (¼ W):

```
sarı ──[10 kΩ]──┬── GPIO27 (akış 1) / GPIO26 (akış 2)
                └──[10 kΩ]──[10 kΩ]── GND
```

Breadboard delik haritası: `docs/baglanti_rehberi.html`, "Direnç haritası" bölümü.

Sensörün çıkış yapısı (içindeki pull-up direnci) datasheet'te yazmıyor. Hesaplanan HIGH
değerleri (5 V besleme; ESP32 sınırları: HIGH ≥ 2,475 V, mutlak en fazla 3,6 V):

| Sensörün iç pull-up'ı | 10k / 20k, ESP32 takılı değil | 10k / 20k, ESP32 takılı | 4,7k / 20k, ESP32 takılı |
|---|---|---|---|
| yok (doğrudan sürme) | 3,33 V | 3,33 V | 3,99 V ✗ |
| 5 kΩ | 2,86 V | 2,93 V | 3,36 V |
| 10 kΩ | 2,50 V | 2,65 V | 2,95 V |
| 20 kΩ | 2,00 V | 2,27 V ✗ | 2,45 V ✗ |

- En kötü durumda (5,1 V, %5 toleranslı dirençler) pin 3,48 V görür, sınırın altında ✓.
- LOW en kötü durumda 0,72 V (sınır 0,825 V) ✓.
- **ESP32 takılmadan önce** orta nokta ölçülür: HIGH **2,6–3,5 V** ise bağlanır. 2,6 V'un
  altındaysa üstteki 10 kΩ **4,7 kΩ** ile değiştirilip yeniden ölçülür. 4,7 kΩ ölçmeden
  kullanılmaz: çıkış doğrudan sürmeliyse pine ~4 V gider.
- 1 kΩ / 2 kΩ gibi küçük değerler kullanılmaz; sensörün iç direnciyle HIGH 1 V'un altına inebilir.
- 4 kanallı BSS138 seviye dönüştürücü modülü bulunursa iç dirençten bağımsız çalışan alternatiftir.

Yazılımda değişiklik gerekmez (`INPUT_PULLUP` + düşen kenar sayımı). Sinyal kablolarını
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

### 2.3 Pompa rölesi (karar: 2026-12-22, MOSFET yerine röle)
Pompa sadece aç/kapa kullanıldığı için röle yeterli. Röle PWM ile hız ayarı yapamaz ve sık
aç/kapa için uygun değildir.
- **Modül:** tek kanal, **5 V bobinli** (SRD-05VDC gibi), kontağı en az 30 VDC 5 A. H / L tetik
  jumper'lı ve 3,3 V ile çalışan model tercih edilir. ⚠ Modül henüz belli değil.
- **Güç tarafı:** 24 V + → **COM**; **NO** → pompa `+`; pompa `−` → GND yıldız noktası (kalın
  kablo). **NC boş kalır:** enerji kesilince pompa durur.
- **Kontrol tarafı:** VCC → düşürücünün 5 V'u (bobin ~80 mA, ESP32'nin 3V3 pininden
  beslenmez), GND → GND, IN → GPIO25.
- **Flyback diyot** pompanın uçlarında: katot (çizgili) `+`'da (1N5819 / SS34). Modülün
  üstündeki diyot yalnızca bobini korur.
- **IN'e pull-up / pull-down takılmaz.** IN boştayken röle bırakık kalır, bu yüzden ESP32
  açılırken pompa çalışmaz. LOW tetikli modülde GND'ye direnç röleyi tetikleyebilir.
- **Tetik yönü:** HIGH tetikli modülde `PUMP_RELAY = RELAY_HIGH_TRIGGER`, LOW tetiklide
  `RELAY_LOW_TRIGGER`. Varsayılan `RELAY_UNKNOWN`: kart röle pinine dokunmaz, AÇ komutunu reddeder.
  Yön ölçülüp yazılıma girilmeden IN, GPIO25'e bağlanmaz. Ters ayarda pompa açılışta çalışır
  ve yerel susuz çalışma koruması da onu durduramaz.
- **Kontroller (ESP32 bağlı değilken):** IN boştayken gerilim 3,6 V'u geçmemeli. IN 3,3 V'a ve
  GND'ye değdirildiğinde birinde çekmeli, diğerinde bırakmalı. İkisinde de çekiyorsa modül
  3,3 V ile kapanmıyor demektir. Ayrı `JD-VCC` ucu olan modülde jumper çıkarılıp VCC 3V3'ten,
  JD-VCC 5 V'tan beslenerek çözülür.
- **Kontak yapışırsa** yazılım pompayı durduramaz; sunucu yalnızca `PUMP_NOT_STOPPED` uyarısı
  verir. 24 V + hattına elle kapatılabilen bir anahtar konması önerilir.

### 2.4 Güç
- Pompa: 24 V, 920 mA (datasheet). Güç kaynağı en az **24 V 2 A** olmalı (kalkış akımı için pay).
- ESP32 ve sensörler: 5 V. USB ya da 24→5 V düşürücü (LM2596 / MP1584 gibi, en az 1 A).
- Sensörlerin 5 V'u ile ESP32'nin 5 V'u aynı kaynaktan gelebilir.
- Pompa kalkarken 24 V hattı anlık düşebilir. Rölenin COM tarafına, 24 V + ile − arasına **470 µF** kondansatör
  koyun. 5 V düşerse ESP32 yeniden başlar; açılışta pompa kapalı kalır (güvenli taraf).

### 2.6 Topraklama (GND) — basınç ölçümü için önemli
Basınç sinyali 0,5 bar için sadece ~0,17 V değişiyor: **1 mV ≈ 0,003 bar.** Pompanın ~1 A'lik
akımı ESP32'nin GND kablosundan geçerse, kablo direncindeki küçük düşüş bile (0,05 Ω × 1 A =
50 mV ≈ 0,15 bar) pompa açıkken basıncı yanlış gösterir.
- Pompanın akım yolu (24 V + → röle → pompa → 24 V −) kendi kalın kablolarıyla **doğrudan
  güç kaynağına** dönmeli.
- ESP32 GND'si güç kaynağının eksisine **tek bir noktadan** bağlanmalı (yıldız bağlantı).
- Breadboard'un − hattı **düşürücünün OUT− ucuna** bağlanır, ESP32'nin GND pinine değil. Röle
  bobini (~80 mA), ekran ve akış sensörleri GND'yi bu hattan alır; akımları ESP32 kartından geçmez.
- Uzun breadboard'larda + / − hatları ortadan kopuk olabilir; iki yarı kabloyla birleştirilir.
- Basınç sensörünün GND'si ve 100 nF, ESP32'nin **kendilerine ayrılmış** GND pinine (sağ sıra, 21'in altı) gelir; röle ya da ekran bu pini paylaşmaz.
- Röle kontağı pompanın devresini ESP32'den ayırır; pompanın eksisi yine de yıldız noktasına gitmeli.

### 2.5 Load cell — Senaryo B (karar: 2026-12-23, kullanılacak)
- Dolu damacana ~10.5 kg (10 L su + boş damacana ⚠). Üstüne bir de platform gelir.
  **20 kg'lık** tek bar load cell uygun olur ⚠.
- HX711 3.3 V ile beslenir, böylece DT ucunun gerilimi ESP32 ile uyumlu olur.
- **Hortumlar teraziyi çekmemeli:** depoya giren ve çıkan hortumlar gevşek dursun ve terazinin dışında bir
  yere tutturulsun. Gergin hortum ağırlığı, dolayısıyla kaçak hesabını bozar.
- Yazılımda açık (`HAS_LOAD_CELL 1`). "HX711" (Bogdan Necula) kütüphanesi gerekir. Kalibre edilene kadar
  kart ağırlık göndermez, ekranda `Depo: kalibrasyonsuz` yazar.

### 2.7 LCD ekran (20x4, I2C)
Ürün: [Robotistan 20x4 I2C LCD](https://www.robotistan.com/20x4-lcd-ekran-i2c-lehimli-mavi-display).
Sayfada yazanlar: 5 V besleme, adres **0x3F**, uç sırası GND VCC SDA SCL.
- VCC → düşürücünün 5 V'u, GND → GND, SDA → GPIO21, SCL → GPIO22.
- **Gerilim ⚠:** ürün sayfası I2C pull-up dirençlerini belirtmiyor; bu tip modüllerde SDA/SCL
  genellikle ~4,7 kΩ ile 5 V'a bağlıdır. SDA→GND ve SCL→GND arasına birer **10 kΩ** konur:
  4,7 kΩ pull-up ile hat ~3,4 V olur. ESP32 bağlanmadan ölçülür, **3,0–3,5 V** olmalı.
  (2,2 kΩ pull-up'ta 4,1 V, 10 kΩ'da 2,5 V çıkar; o zaman direnç değiştirilir.)
- 5 V'luk sürücü çipi HIGH için kâğıt üstünde ~3,5 V ister; 3,4 V pratikte genelde çalışır ama
  garanti değildir. Ekran kararsız olursa kesin çözüm BSS138 seviye dönüştürücüdür.
- I2C hızı 100 kHz, kablo 30 cm'den kısa. Kütüphane gerekmez (`lcd20x4.h`); adres 0x3F, bulunamazsa 0x27 denenir.
- Ekranda: 1) basınç, 2) musluk ve dönüş akışı (L/dk), 3) depodaki su, 4) pompa ve WiFi. Uyarı varsa
  4. satır uyarı ile durumu dönüşümlü gösterir. WiFi kesilse de ölçümler görünür. Ekran kablosu
  çıkarsa kart çalışmaya devam eder, takılınca ekran kendiliğinden düzelir.

## 3. İlk çalıştırma ve kalibrasyon

1. Sitede hesap açın, sonra `venv/Scripts/python.exe tools/register_device.py` çalıştırın. Araç cihazı
   hesaba ekler; sunucu adresini ve cihaz anahtarını `esp32/smart_water_node/secrets.h` dosyasına yazar.
   Aynı dosyaya WiFi adını ve şifresini siz yazın (2,4 GHz ağ).
2. `venv/Scripts/python.exe tools/flash_esp32.py` ile yükleyin (röle yönü belliyse `--relay high` ya da
   `--relay low`). Araç kartın ilk çıktısını gösterir. Önce
   `Pressure zero: 0.5xx V` satırını görmelisiniz.
3. Pompayı uygulamadan açın (`POST /api/devices/<id>/pump {"action":"ON"}`). Musluklar
   kapalıyken basınç ~0.2–0.3 bar, dönüş akışı ~5–8 L/dk civarında olmalı (simülatörün tahmini ⚠).
4. **Akış sensörü kalibrasyonu (Faz 5):** musluktan ölçülü bir kaba tam 1 L doldurun. Serial
   çıktısından toplam sayımı not edin ve `PULSES_PER_L_1` değerini ona göre düzeltin. Dönüş
   sensörü (`PULSES_PER_L_2`) için de aynısını yapın.
5. **Load cell kalibrasyonu (Senaryo B):** Serial Monitor'e komut yazın:
   - `t`: dara alır. **Boş damacana terazinin üstündeyken** gönderin.
   - `c 2000`: boş damacananın yanına bilinen bir ağırlık (ör. 2000 g) koyup gönderin.
   - `p`: o anki ağırlığı yazdırır.

   Değerler kartın kalıcı belleğinde saklanır.
   Dara boş damacanayla alındığı için sunucudaki `tank_empty_weight_g` **0** kalır (varsayılan).
   Ekrandaki ve sunucudaki depo değeri böylece aynı olur.
6. **Kaçak hesabı kalibrasyonu (yaklaşık 3 dakika):** pompa çalışırken `venv/Scripts/python.exe
   tools/calibrate_leak.py` çalıştırın. **Kaçak musluğu kapalıyken** normal musluğu kapalı / yarım açık / tam
   açık konumda bekletmenizi söyler. Akış sensörü ayarı (4. adım) **önce** yapılmalı; pompa ya da sensör
   değişirse tekrarlanmalı.
   - **Doğruluk ölçümü:** kaçak musluğundan akan suyu 1 dakika ölçekli kaba alıp ekrandaki değerle karşılaştırın.
   - Bu adım load cell kalibre edildiyse de yapılmalı: load cell miktarı daha isabetli ölçer, pompa hesabı daha
     hızlı tepki verir. Sistem ikisini birlikte kullanır ve erken durdurma için birbirine doğrulatır.
7. **Depo seviyesi kaynağı:**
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

## 5. Kaçak hesabının sınırları
- Akış sensörleri ~1 L/dk altını göremez. Çok az açık bir musluk küçük kaçak gibi görünür; sistem uyarı verir
  ama pompayı durdurmaz.
- 1,4 L/dk ve üstü kaçakta pompa durur, 0,6 L/dk ve üstünde uyarı verilir (`leak_alarm_lpm`, `leak_warn_lpm`).
- Kalibrasyon yapılmadan miktar bilinmez; sadece ani bir kaçak için uyarı verilir.
- Rakamlar simülasyondan. Gerçek doğruluk düzenekte ölçülmeli (3. bölüm, 6. adım).
