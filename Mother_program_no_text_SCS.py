import json
from time import sleep, ticks_ms, ticks_diff
from machine import Pin, PWM, UART
import network
from umqtt.simple import MQTTClient
import secrets
from gps_simple import GPS_SIMPLE
from uthingsboard.client import TBDeviceMqttClient
import gc
from gpio_lcd import GpioLcd
import MPU_Batteri_tilslutning_Child_SCS


BUZZER_PIN = 14 
buzzer_pin = Pin(BUZZER_PIN, Pin.OUT)
buzzer_pwm = PWM(buzzer_pin, duty=0)

lcd = GpioLcd(rs_pin=Pin(27), enable_pin=Pin(25),
              d4_pin=Pin(33), d5_pin=Pin(32), d6_pin=Pin(21), d7_pin=Pin(22),
              num_lines=4, num_columns=20)

led1 = Pin(26, Pin.OUT)
led1.off()


def vis_paa_lcd(l1="", l2="", l3="", l4=""):
    lcd.clear()
    linjer = [l1, l2, l3, l4]
    for i, tekst in enumerate(linjer):
        if tekst:
            lcd.move_to(0, i)
            lcd.putstr(str(tekst)[:20])


alarm_movement = 0.00002


ARMING_DELAY_MS = 30000        
STILLSTAND_KRAV_MS = 180000    
TELEMETRY_INTERVAL_MS = 10000  
SENSOR_INTERVAL_MS = 5000      


alarm_active = False
system_running = False
activation_time = None
auto_watch_enabled = True
sidste_bevaegelse_tid = ticks_ms()
sidste_telemetry_tid = 0
sidste_sensor_tid = 0
ref_lat = None
ref_longi = None


bat_procent = 0
bat_tekst = "--t --m" 
bat_minutter = 0
bat_adc = 0
mpu_temp = None


class GPSLaeser:
    def __init__(self, port=2, speed=9600):
        self.uart = UART(port, speed)
        self.gps = GPS_SIMPLE(self.uart)
        self.seneste_speed = 0.0

    def laes(self):
        """Aflæser GPS-modulet og returnerer (har_gps, ny_lat, ny_longi)"""
        if self.gps.receive_nmea_data():
            if self.gps.get_validity() == "A":
                ny_speed = self.gps.get_speed()
                if ny_speed is not None:
                    self.seneste_speed = ny_speed
                return True, self.gps.get_latitude(), self.gps.get_longitude()
        return False, None, None


gps_laeser = GPSLaeser(port=2, speed=9600)

def buzzer_alarm(pwm_object, frequency, tone_duration, silence_duration):
    """Afspiller lyd og blinker med LED uden at spamme ThingsBoard"""
    led1.on()
    pwm_object.duty(512)
    pwm_object.freq(frequency)
    sleep(tone_duration)
    led1.off()
    pwm_object.duty(0)
    sleep(silence_duration)

def armer_alarm_nu(kilde="3 min. stilstand"):
    """Aktiverer GPS-overvågningen øjeblikkeligt uden 30 sek. ekstra ventetid"""
    global system_running, alarm_active, activation_time, auto_watch_enabled
    print(f">>> Alarm ARMERET ({kilde}) <<<")
    vis_paa_lcd("Alarm ARMERET!", f"Via: {kilde}", "Overvaager GPS...")
    system_running = True
    alarm_active = False
    auto_watch_enabled = False
    activation_time = None
    client.send_attributes({"Program_enabled": True})
    client.send_telemetry({
        "system_status": "Overvaager aktivt",
        "buzzer_active": False,
        "alarm_besked": "Ingen alarm"
    })

def start_manuel_overvaagning():
    """Starter overvågning manuelt fra ThingsBoard med 30 sek. nedtælling"""
    global system_running, alarm_active, activation_time, auto_watch_enabled, ref_lat, ref_longi
    print(">>> Program TAENDT (Thingsboard) – 30 sek. nedtaelling <<<")
    vis_paa_lcd("Program TAENDT", "Via: Thingsboard", "Starter om 30 sek.")
    system_running = True
    alarm_active = False
    auto_watch_enabled = False
    ref_lat = None
    ref_longi = None
    activation_time = ticks_ms()
    client.send_attributes({"Program_enabled": True})
    client.send_telemetry({
        "buzzer_active": False,
        "alarm_besked": "Ingen alarm"
    })

def nulstil_til_start():
    """Nulstiller hele programmet og starter forfra med 3 min. stilstandstjek"""
    global system_running, alarm_active, activation_time, auto_watch_enabled
    global sidste_bevaegelse_tid, ref_lat, ref_longi
    print(">>> NULSTILLER PROGRAM – afventer 3 min. stilstand <<<")
    vis_paa_lcd("Nulstiller...", "Afventer 3 min.", "stilstand...")
    system_running = False
    alarm_active = False
    auto_watch_enabled = True
    activation_time = None
    ref_lat = None
    ref_longi = None
    sidste_bevaegelse_tid = ticks_ms()
    led1.off()
    buzzer_pwm.duty(0)
    client.send_attributes({"Program_enabled": False})
    client.send_telemetry({
        "buzzer_active": False,
        "system_status": "Afventer stilstand",
        "alarm_besked": "Ingen alarm"
    })
    sleep(1)

def haandter_gps(sensor_linje):
    """Samlet funktion til stilstandstjek, GPS-overvågning, alarm og LCD-visning"""
    global ref_lat, ref_longi, sidste_bevaegelse_tid, activation_time
    global alarm_active, sidste_telemetry_tid

    har_gps, ny_lat, ny_longi = gps_laeser.laes()

    
    if not system_running and auto_watch_enabled:
        if har_gps:
            if ref_lat is None or ref_longi is None:
                ref_lat = ny_lat
                ref_longi = ny_longi
                sidste_bevaegelse_tid = ticks_ms()
            if abs(ny_lat - ref_lat) > alarm_movement or abs(ny_longi - ref_longi) > alarm_movement:
                ref_lat = ny_lat
                ref_longi = ny_longi
                sidste_bevaegelse_tid = ticks_ms()
                print("Bevaegelse registreret - nulstiller 3 min. timer")

        stilstand_ms = ticks_diff(ticks_ms(), sidste_bevaegelse_tid)
        if stilstand_ms >= STILLSTAND_KRAV_MS:
            armer_alarm_nu(kilde="3 min. stilstand")
        else:
            sek_tilbage = int((STILLSTAND_KRAV_MS - stilstand_ms) / 1000) + 1
            if har_gps:
                vis_paa_lcd(
                    f"Armerer om: {sek_tilbage}s",
                    f"Lat:{ny_lat:.5f} B:{bat_procent}%",
                    f"Lon:{ny_longi:.5f}",
                    sensor_linje
                )
            else:
                vis_paa_lcd(
                    "Afventer stilstand",
                    f"Armerer om: {sek_tilbage}s",
                    "Soeger GPS-signal...",
                    sensor_linje
                )
            sleep(0.5)
        return

    
    if system_running:
        if activation_time is not None:
            forloebet = ticks_diff(ticks_ms(), activation_time)
            if forloebet < ARMING_DELAY_MS:
                sek = int((ARMING_DELAY_MS - forloebet) / 1000) + 1
                vis_paa_lcd("Aktiverer alarm om:", f"{sek} sekunder...", "", sensor_linje)
                sleep(0.5)
                return
            else:
                print(">>> 30 sekunder gaaet – GPS-overvaagning er nu AKTIV! <<<")
                activation_time = None
                if har_gps:
                    ref_lat = ny_lat
                    ref_longi = ny_longi
                client.send_telemetry({"system_status": "Overvaager aktivt"})

        if har_gps:
            if ref_lat is None or ref_longi is None:
                ref_lat = ny_lat
                ref_longi = ny_longi

            if not alarm_active:
                if abs(ny_lat - ref_lat) > alarm_movement or abs(ny_longi - ref_longi) > alarm_movement:
                    print(">>> ALARM! Cyklen er sat i bevaegelse! <<<")
                    alarm_active = True
                    client.send_telemetry({
                        "latitude": ny_lat,
                        "longitude": ny_longi,
                        "speed": gps_laeser.seneste_speed,
                        "validity": "A",
                        "adc": bat_adc,
                        "batteri_procent": bat_procent,
                        "resttid": bat_tekst,
                        "resttid_minutter": bat_minutter,
                        "buzzer_active": True,
                        "system_status": "ALARM! RYKKET SIG!",
                        "alarm_besked": "RYKKET SIG"
                    })
                    sidste_telemetry_tid = ticks_ms()

            if alarm_active:
                if ticks_diff(ticks_ms(), sidste_telemetry_tid) >= TELEMETRY_INTERVAL_MS:
                    client.send_telemetry({
                        "latitude": ny_lat,
                        "longitude": ny_longi,
                        "speed": gps_laeser.seneste_speed,
                        "validity": "A",
                        "adc": bat_adc,
                        "batteri_procent": bat_procent,
                        "resttid": bat_tekst,
                        "resttid_minutter": bat_minutter,
                        "buzzer_active": True,
                        "system_status": "ALARM! RYKKET SIG!"
                    })
                    sidste_telemetry_tid = ticks_ms()
                    print("Sendte 10-sekunders GPS-opdatering til ThingsBoard")

            vis_paa_lcd(
                "ALARM! RYKKET SIG!" if alarm_active else f"Overvaager Spd:{gps_laeser.seneste_speed:.0f}",
                f"Lat:{ny_lat:.5f} B:{bat_procent}%",
                f"Lon:{ny_longi:.5f}",
                sensor_linje
            )
        else:
            if not alarm_active:
                vis_paa_lcd("Overvaager aktivt", "Venter paa gyldigt", "GPS-signal...", sensor_linje)

        if alarm_active:
            buzzer_alarm(buzzer_pwm, 440, 0.3, 0.2)
        else:
            sleep(0.5)
    else:
        
        sleep(0.5)
    
def handler(req_id, method, params):
    """Handler callback til at modtage RPC fra ThingsBoard"""
    global alarm_active, system_running, activation_time, auto_watch_enabled, ref_lat, ref_longi
    print(f'Response {req_id}: {method}, params {params}')
    try:
        if method == "Program_switch":
            if params == True:
                start_manuel_overvaagning()
            else:
                print(">>> Program SLUKKET fra Thingsboard <<<")
                vis_paa_lcd("Program SLUKKET", "Venter paa input", "fra Thingsboard...")
                system_running = False
                alarm_active = False
                auto_watch_enabled = False
                activation_time = None
                ref_lat = None
                ref_longi = None
                led1.off()
                buzzer_pwm.duty(0)
                client.send_attributes({"Program_enabled": False})
                client.send_telemetry({
                    "buzzer_active": False,
                    "system_status": "Slukket",
                    "alarm_besked": "Ingen alarm"
                })
        elif method == "Reset_program":
            nulstil_til_start()
    except TypeError as e:
        print(e)
        vis_paa_lcd("Fejl i RPC:", str(e))

def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        vis_paa_lcd("Forbinder til WiFi", "Vent venligst...")
        wlan.connect(secrets.SSID, secrets.PASSWORD)
        while not wlan.isconnected():
            sleep(0.5)
    print("WiFi forbundet!")
    vis_paa_lcd("WiFi forbundet!")
    sleep(1)


connect_wifi()
vis_paa_lcd("Forbinder til", "Thingsboard...")
client = TBDeviceMqttClient(secrets.SERVER_IP_ADDRESS, access_token=secrets.ACCESS_TOKEN)
client.connect()
print("Connected to Thingsboard! Afventer 3 min. stilstand...")
vis_paa_lcd("Thingsboard OK!", "Maaler stilstand", "Armerer efter 3 min")

client.send_attributes({"Program_enabled": False})
client.send_telemetry({
    "buzzer_active": False,
    "system_status": "Afventer stilstand",
    "alarm_besked": "Ingen alarm"
})


client.set_server_side_rpc_request_handler(handler)


sidste_bevaegelse_tid = ticks_ms()
sidste_sensor_tid = ticks_ms() - SENSOR_INTERVAL_MS

ha_client = MQTTClient(
     client_id="esp32_lucia",
     server="192.168.117.10",
     port=1883,
     user=secrets.MQTT_USER,
     password=secrets.MQTT_PASSWORD
 )
 

while True:
    try:
        if gc.mem_free() < 2000:
            gc.collect()

        
        client.check_msg()
        
        ha_client.connect()
        
        
        MPU_Batteri_tilslutning_Child_SCS.check_movement()

    
        if ticks_diff(ticks_ms(), sidste_sensor_tid) >= SENSOR_INTERVAL_MS:
            bat_data = MPU_Batteri_tilslutning_Child_SCS.hent_batteri()
            bat_tekst = bat_data["tid_tekst"]
            bat_minutter = bat_data["tid_minutter"]
            bat_procent = int(bat_data["procent"])
            bat_adc = bat_data["adc"]
            mpu_temp = MPU_Batteri_tilslutning_Child_SCS.hent_temperatur()

            client.send_telemetry({
                "adc": bat_adc,
                "batteri_procent": bat_procent,
                "resttid": bat_tekst,
                "resttid_minutter": bat_minutter
            })
            sidste_sensor_tid = ticks_ms()

        
        temp_str = f"{mpu_temp:.1f}C" if mpu_temp is not None else "N/A"
        sensor_linje = f"T:{temp_str} B:{bat_tekst}"
        haandter_gps(sensor_linje)

    except KeyboardInterrupt:
        print("Disconnected!")
        vis_paa_lcd("Afbrudt!", "Disconnected")
        led1.off()
        buzzer_pwm.duty(0)
        client.disconnect()
        break

