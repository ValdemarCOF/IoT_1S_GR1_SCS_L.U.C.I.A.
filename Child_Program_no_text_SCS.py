from machine import I2C, Pin, ADC
from time import sleep
from mpu6050 import MPU6050


i2c = I2C(0, scl=Pin(18), sda=Pin(19))
imu = MPU6050(i2c)

adc_bat = ADC(Pin(35))
adc_bat.atten(ADC.ATTN_11DB)

FALD_PR_TIME = 0.241



lys = Pin(12, Pin.OUT)
lys.off()


GRAENSE = 2000


print("Kalibrerer sensor...")
sleep(2)

startmåling = imu.get_values()

def hent_temperatur():
    try:
        data = imu.get_values()
        temperatur = round(data["temperature celsius"], 2)
        return temperatur
    except Exception as e:
        print("Fejl ved aflæsning af MPU temperatur:", e)
        return None
    



def check_movement():
    global startmåling
    try:
        starthastighed = imu.get_values()

        
        Bikemovement = (
            abs(starthastighed['acceleration x'] - startmåling['acceleration x']) +
            abs(starthastighed['acceleration y'] - startmåling['acceleration y']) +
            abs(starthastighed['acceleration z'] - startmåling['acceleration z'])
        )

        bevaegelse_afrundet = round(Bikemovement)

        
        if Bikemovement < GRAENSE:
            lys.on()
            lys_status = True
        
        else:
            lys.off()
            lys_status = False

        
        startmåling = starthastighed

        return bevaegelse_afrundet, lys_status

    except Exception as e:
        print("Fejl ved aflæsning af bevægelse:", e)
        return None, False


def hent_batteri():
    adc_sum = 0
    for _ in range(10):
        adc_sum += adc_bat.read()
        sleep(0.01)
    x = adc_sum // 10

    y = 0.001832 * x - 0.5632
    procent = max(0, min(100, (y - 3.00) / (4.20 - 3.00) * 100))

    spaending_tilbage = max(0.0, y - 3.00)
    estimeret_timer = spaending_tilbage / FALD_PR_TIME
    timer = int(estimeret_timer)
    minutter = int((estimeret_timer - timer) * 60)

    return {
        "adc": x,
        "spaending": round(y, 2),
        "procent": round(procent, 0),
        "tid_tekst": "%dt %02dm" % (timer, minutter),
        "tid_minutter": (timer * 60) + minutter
    }




print("Sensor klar!")










