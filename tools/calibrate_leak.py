"""Kaçak hesabını düzeneğe göre ayarlar (yaklaşık 3 dakika). / Calibrates the leak estimate on the rig.

    venv/Scripts/python.exe tools/calibrate_leak.py                                 # internetteki sunucu
    venv/Scripts/python.exe tools/calibrate_leak.py --server http://localhost:5000

Pompa çalışırken ve KAÇAK MUSLUĞU KAPALIYKEN, normal musluk üç konumda ölçülür: kapalı, yarım açık, tam açık.
Musluk suyu ayrı kaba gider: depo dolu (5 litre), kap boş başlamalı. Toplam yaklaşık 5 litre harcadığı için
son adımdan önce kaptaki suyu depoya geri dökmeniz istenir; yoksa su biter ve pompa durur.
Akış sensörü, basınç sensörü ya da pompa değişirse tekrar yapılmalı. Site hesabının şifresi sorulur, saklanmaz.
"""
import argparse
import getpass
import sys
import time
import urllib.error

from register_device import ONLINE, call

STEPS = ("Normal musluk tamamen KAPALI", "Normal musluk YARIM AÇIK", "Normal musluk TAM AÇIK")


class Stop(Exception):
    pass


def request(server, token, method, path, body=None):
    status, reply = call(server, method, path, body, token)
    if status not in (200, 201, 202):
        raise Stop(reply.get("error", f"HTTP {status}"))
    return reply


def choose(devices):
    if not devices:
        raise Stop("Bu hesapta cihaz yok. Önce tools/register_device.py çalıştırın.")
    if len(devices) == 1:
        return devices[0]
    for i, d in enumerate(devices, 1):
        print(f"  {i}) {d['name']} ({'çevrimiçi' if d['online'] else 'çevrim dışı'})")
    answer = input("Hangi cihaz? ").strip()
    if not answer.isdigit() or not 1 <= int(answer) <= len(devices):
        raise Stop("Geçersiz seçim")
    return devices[int(answer) - 1]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default=ONLINE)
    ap.add_argument("--seconds", type=int, default=40, help="her konumda bekleme süresi")
    args = ap.parse_args()
    server, url, token = args.server.rstrip("/"), None, None
    try:
        email = input("E-posta: ").strip()
        status, reply = call(server, "POST", "/api/auth/login",
                             {"email": email, "password": getpass.getpass("Şifre (yazarken görünmez): ")})
        if status != 200:
            raise Stop(reply.get("error", f"Giriş yapılamadı (HTTP {status})"))
        token = reply["access_token"]
        device = choose(request(server, token, "GET", "/api/devices")["devices"])
        if not device["online"] or device["pump_state"] != "ON":
            raise Stop("Cihaz çevrimiçi ve pompa ÇALIŞIYOR olmalı. Pompayı siteden açıp tekrar deneyin.")
        print("\nDeponun dolu (5 litre), su kabının boş olduğundan emin olun.")
        input("KAÇAK MUSLUĞUNU TAMAMEN KAPATIN ve kalibrasyon bitene kadar açmayın. Hazırsa Enter'a basın.")
        url = f"/api/devices/{device['id']}/leak-calibration"
        request(server, token, "POST", url, {"action": "start"})
        for step in STEPS:
            if step is STEPS[-1]:
                input("\nMusluğu KAPATIN, kaptaki suyu depoya geri dökün, sonra Enter'a basın.")
            input(f"\n{step} konuma getirin ve hemen Enter'a basın.")
            before = request(server, token, "GET", url)["readings"]
            time.sleep(args.seconds)
            state = request(server, token, "GET", url)
            print(f"  {state['readings'] - before} ölçüm alındı, basınç aralığı "
                  f"{state['pressure_min'] or 0:.2f}-{state['pressure_max'] or 0:.2f} bar")
            if state["readings"] == before:
                raise Stop("Yeni ölçüm gelmedi. ESP32'nin bağlantısını ve pompayı kontrol edin.")
        curve = request(server, token, "POST", url, {"action": "finish"})["curve"]
        url = None
        print(f"\nTAMAM: {curve['readings']} ölçüm kullanıldı, ölçümlerin dağılımı {curve['spread_lpm']:.2f} L/dk.")
        print("Musluğu kapatın ve kaptaki suyu depoya geri dökün. Kaçak musluğunu biraz açıp ekranda ya da sitede kaçak uyarısını deneyin.")
        return 0
    except (Stop, urllib.error.URLError, TimeoutError) as e:
        print("\nSORUN:", e)
    except KeyboardInterrupt:
        print("\nDurduruldu.")
    if url:
        try:
            call(server, "POST", url, {"action": "cancel"}, token)
            print("Kalibrasyon iptal edildi, eski ayar değişmedi.")
        except (urllib.error.URLError, TimeoutError):
            print("Sunucuya ulaşılamadı; yarım kalan kalibrasyon 30 dakika içinde kendiliğinden biter.")
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
