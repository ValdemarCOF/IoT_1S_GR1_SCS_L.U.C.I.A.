from machine import Pin, ADC
import time
from time import sleep
import requests
import secrets
import json
from neopixel import NeoPixel
from gpio_lcd import GpioLcd

# Hardware opsætning (fra dit første script)
Relæ = Pin(12, Pin.OUT)
adc_bat = ADC(Pin(35))
adc_bat.atten(ADC.ATTN_11DB)
pb1 = Pin(4, Pin.IN, Pin.PULL_UP)

lcd = GpioLcd(
    rs_pin=Pin(27),
    enable_pin=Pin(25),
    d4_pin=Pin(33),
    d5_pin=Pin(32),
    d6_pin=Pin(21),
    d7_pin=Pin(22),
    num_lines=4,
    num_columns=20,
)

PlanB = """{"limit": 5, "filters": "", "total": 5, "records": [{"PriceArea": "DK1", "CO2Emission": 173.0, "Minutes5DK": "2026-11-17T09:05:00", "Minutes5UTC": "2026-11-17T08:05:00"}, {"PriceArea": "DK2", "CO2Emission": 135.0, "Minutes5DK": "2026-11-17T09:05:00", "Minutes5UTC": "2026-11-17T08:05:00"}, {"PriceArea": "DK1", "CO2Emission": 175.0, "Minutes5DK": "2026-11-17T09:00:00", "Minutes5UTC": "2026-11-17T08:00:00"}, {"PriceArea": "DK2", "CO2Emission": 139.0, "Minutes5DK": "2026-11-17T09:00:00", "Minutes5UTC": "2026-11-17T08:00:00"}, {"PriceArea": "DK1", "CO2Emission": 189.0, "Minutes5DK": "2026-11-17T08:55:00", "Minutes5UTC": "2026-11-17T07:55:00"}], "dataset": "CO2Emis"}"""
Data = json.loads(PlanB)


class NeoPixelLED4:
    def __init__(self, pin, antal):
        print("[+] __init__ kaldes")
        self.pin = pin
        self.antal = antal
        neo_pin = Pin(self.pin, Pin.OUT)
        self.np = NeoPixel(neo_pin, self.antal)

    def tænd_en(self, pid, r, g, b):
        self.np[pid] = (r, g, b)
        self.np.write()

    def sluk_alle(self):
        for i in range(self.antal):
            self.np[i] = (0, 0, 0)
        self.np.write()


class CO2Fetcher:
    def __init__(self, url, fallback_data):
        self.url = url
        self.fallback_data = fallback_data
        self.records = fallback_data["records"]

    def hent_data(self):
        print("CO2 kaldes...")
        try:
            response = requests.get(url=self.url)
            if response.status_code != 200:
                print("PlanB_Co2 (status:", response.status_code, ")")
                response.close()
                self.records = self.fallback_data["records"]
                return self.records

            result = response.json()
            response.close()
            records = result.get("records", [])
            print(records)
            self.records = records if records else self.fallback_data["records"]
            return self.records

        except Exception as e:
            print("Netværksfejl, bruger PlanB:", e)
            self.records = self.fallback_data["records"]
            return self.records

    def __call__(self):
        return self.hent_data()


ring = NeoPixelLED4(26, 12)
Relæ.off()

# Opretter objektet med det oprindelige navn, så resten af koden virker uændret
get_data_co2 = CO2Fetcher(
    url="https://api.energidataservice.dk/dataset/CO2Emis?limit=2",
    fallback_data=Data
)

records = get_data_co2()
sidste_co2_opdatering = time.ticks_ms()
CO2_INTERVAL_MS = 300000  # Opdater CO2 hvert 5. minut

print("Starter overvågning af CO2 og batteri...\n")

while True:
    # 1. Opdater CO2-data hvert 5. minut
    if time.ticks_diff(time.ticks_ms(), sidste_co2_opdatering) >= CO2_INTERVAL_MS:
        records = get_data_co2()
        sidste_co2_opdatering = time.ticks_ms()

    # 2. Mål batterispænding (gennemsnit af 10 målinger)
    adc_sum = 0
    for _ in range(10):
        adc_sum += adc_bat.read()
        sleep(0.02)

    x = adc_sum // 10
    y = 0.00135135 * x + 0.189193  # Førstgradsligning til at udregne spænding | y = ax + b
    procent = (y - 3.00) / (4.20 - 3.00) * 100
    procent = max(0, min(100, procent))

    # 3. Hent aktuel CO2-værdi (records[0] er DK1)
    co2 = records[0]["CO2Emission"]

    # 4. Styr relæ og NeoPixel ud fra CO2-grænsen på 172 g/kWh
    if pb1.value() == 0:
        print("Knap holdes inde - Relæ slukket til måling")
        Relæ.off()
        ring.sluk_alle()
        ring.tænd_en(0, 0, 0, 30)  # Lyser blåt under manuel måling
    elif co2 <= 50:
        ring.sluk_alle()
        print("Grøn energi | CO2: %.0f g/kWh | Batteri: %.0f%%" % (co2, procent))
        Relæ.on()
        ring.tænd_en(0, 0, 30, 0)  # Grøn LED
        status_tekst = "Groen energi"
    else:
        print("Ikke grøn energi | CO2: %.0f g/kWh | Batteri: %.0f%%" % (co2, procent))
        Relæ.off()
        ring.tænd_en(0, 30, 0, 0)  # Rød LED
        status_tekst = "Ikke groen energi"

    print(f"ADC: {x} | Bat: {y:.2f} V | {procent:3.0f}% ")

    # 5. Opdater alle 4 linjer på LCD-skærmen samlet
    lcd.move_to(0, 0)
    lcd.putstr("CO2: %.0f g/kWh" % (co2))
    lcd.move_to(0, 1)
    lcd.putstr("Pin: %.3f V" % (y))
    lcd.move_to(0, 2)
    lcd.putstr("Batteri: %.0f%%" % (procent))

    sleep(1)
