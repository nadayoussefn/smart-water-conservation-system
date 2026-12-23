# API değişiklikleri — donanım entegrasyonu (Faz 1–3 ve 6)

Web sitesi ekibi için. Ayrıntılı kılavuz (`FRONTEND_GUIDE.md`, `README.md`) Faz 7'de
güncellenecek. Bu sayfa şimdiye kadar değişenleri listeler.

Düzenekte vana ve ıslaklık sensörü yok; yerine **pompa** (aç/kapa), **iki akış sensörü**
(musluk + dönüş hattı) ve isteğe bağlı **load cell** (depo ağırlığı) var.

## Kaldırılanlar (kod yorum satırında duruyor, nihai karar Faz 8'de)

| Eski | Yeni |
|---|---|
| `POST /api/devices/<id>/valve` `{"action": "OPEN"\|"CLOSE"}` | `POST /api/devices/<id>/pump` `{"action": "ON"\|"OFF"}` |
| `GET /api/devices/<id>/valve-commands` | `GET /api/devices/<id>/pump-commands` (`pump_commands` listesi) |
| Cihazda `valve_state` | `pump_state`: `ON` / `OFF` / `UNKNOWN` |
| Ayar `auto_shutoff` | Ayar `auto_pump_stop` |
| Dashboard `summary.valves_closed` | `summary.pumps_running` |
| `/api/live` cihazlarında `valve_state` | `pump_state` |
| Okumalarda `leak_sensor`, `valve_state` | Yok |
| Alarm tipi `WATER_DETECTED` | Yok |

## Eklenenler

**Okumalar** (`/api/devices/<id>/readings`, `latest_reading`):
`tap_flow_lpm` (= `flow_rate`, musluk), `return_flow_lpm` (dönüş hattı), `return_volume_l`,
`pump_state`, `tank_weight_g`, `tank_volume_l`, `tank_source` (`load_cell` / `estimate` / null),
`leak_flow_est_lpm`, `leak_volume_est_l` (bkz. "Kaçak miktarı").
`volume_liters` ve tüketim raporları **sadece musluk suyunu** sayar.

**`/api/live`** cihazlarında: `pump_state`, `tap_flow_lpm`, `return_flow_lpm`, `tank_volume_l`, `tank_source`.

**`GET /api/devices/<id>/status`**: `pump_runtime` (`runtime_minutes`, `starts`, `energy_wh`,
`power_w`) ve `tank` (`volume_l`, `source`, `estimate_l`, `capacity_l`, `min_l`,
`level_source_setting`, `water_destination`).

**`POST /api/devices/<id>/tank`** `{"volume_l": 10}`: depoyu doldurunca içindeki su
miktarını bildirir (Senaryo A, tahmin). `{"volume_l": null}` tahmini kapatır.

**Yeni cihaz ayarları** (`PATCH /api/devices/<id>` → `settings`):

| Ayar | Varsayılan | Anlamı |
|---|---|---|
| `auto_pump_stop` | true | Kritik kaçak bulgusunda pompayı otomatik durdur |
| `dry_run_protection` | true | Susuz çalışma / düşük depo durumunda pompayı durdur |
| `dry_run_seconds` | 6 | "Basınç yok" durumunun alarm için sürmesi gereken süre |
| `pump_min_pressure_bar` | 0.05 | Pompa açıkken bunun altı "basınç yok" |
| `pump_off_max_pressure_bar` | 0.08 | Pompa kapalıyken bunun üstü "pompa durmadı" |
| `no_flow_lpm` | 0.5 | Bunun altı "akış yok" |
| `water_destination` | `unknown` | Musluk suyu nereye: `tank` / `container` / `unknown` |
| `tank_capacity_l` | 10 | Damacana hacmi |
| `tank_min_l` | 1.5 | Bunun altında pompa durur |
| `tank_level_source` | `estimate` | `estimate` (Senaryo A) / `load_cell` (Senaryo B) |
| `tank_empty_weight_g` | 0 | Boş damacana ağırlığı (load cell darası) |
| `tank_mismatch_l` | 1 | Load cell ile tahmin bundan fazla ayrışırsa uyarı |

Yeni cihazlarda `min_pressure_bar` varsayılanı 1,0 yerine **0** (kapalı): pompa en fazla ~0,5 bar basıyor.

**Yeni alarm tipleri**: `PUMP_NO_PRESSURE` (kritik), `TANK_LOW` (kritik), `PUMP_NOT_STOPPED`,
`PUMP_LOCAL_STOP`, `LOAD_CELL_FAULT`, `TANK_LEVEL_MISMATCH` (uyarı).

Pompa **hiçbir zaman otomatik açılmaz**; otomatik durdurmadan sonra uygulamadan elle açılmalı.

## Kaçak miktarı (Faz 6)

Kaçak musluğunda sensör yok; miktar su dengesinden hesaplanıyor (`app/services/leak_estimate.py`).

**`/api/live` cihazlarında ve okumalarda yeni alanlar:**
- `leak_flow_est_lpm`: tahmini kaçak, L/dk. `0` = kaçak yok, **`null` = bilinmiyor** (kalibrasyon yok, pompa
  kapalı ya da yeni çalıştı). Sitede `null` için "–" gösterin, 0 yazmayın.
- `leak_source`: `curve` (pompa eğrisi) / `scale` (load cell) / null
- `leak_calibrated` (sadece `/api/live` ve cihazda): kalibrasyon yapılmış mı

**`GET /api/devices/<id>/status`** → `leak`: `flow_lpm`, `source`, `volume_24h_l`, `calibrated`, `calibration_running`.

**Yeni alarm tipleri** (sitede isim verilmezse ham adları görünür):

| Tip | Önem | Önerilen TR / EN başlık |
|---|---|---|
| `LEAK_DETECTED` | kritik, pompayı durdurur | Kaçak var / Leak detected |
| `LEAK_SUSPECTED` | uyarı | Kaçak olabilir / Possible leak |

`leak_detected`, `LEAK_SUSPECTED` için `false` kalır: az açık bir musluk da aynı görünür.
Dönüş akışını da gönderen kartlarda `PRESSURE_DROP` kuralı artık kullanılmaz; musluk açmak pompayı durdurmaz.

**Ayarlar:** `leak_warn_lpm` (0,6) ve `leak_alarm_lpm` (1,4).

**Kalibrasyon:** `GET / POST /api/devices/<id>/leak-calibration`, `{"action": "start" | "finish" | "cancel" | "clear"}`.
Bunun için `tools/calibrate_leak.py` var; siteye düğme eklemek şart değil.
