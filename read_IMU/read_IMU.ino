// ------------------------------------------------------------
//  Author: Miguel A.Lorenzo
//  Date: 03/12/2026
//  Subject: Smart Sensors
//  Master: MSc in Electronic Engineering
//  University: University of Zaragoza EINA/UNIZAR
// ------------------------------------------------------------

#include <ArduinoBLE.h>
#include <Arduino_LSM9DS1.h>

// UUIDs personalizados para el servicio y la característica de aceleración
BLEService postureService("19B10000-E8F2-537E-4F6C-D104768A1214");
BLECharacteristic accelCharacteristic("19B10001-E8F2-537E-4F6C-D104768A1214", BLERead | BLENotify, 12); // 3 floats * 4 bytes = 12 bytes

// Frecuencia de muestreo: 50 Hz -> 20 ms por muestra
const unsigned long SAMPLE_INTERVAL_MS = 20;
unsigned long lastSampleTime = 0;

void setup() {
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, LOW);

  // Inicializar IMU (LSM9DS1 - Rev1)
  if (!IMU.begin()) {
    // Parpadeo rápido si falla el sensor
    while (1) {
      digitalWrite(LED_BUILTIN, HIGH);
      delay(100);
      digitalWrite(LED_BUILTIN, LOW);
      delay(100);
    }
  }

  // Inicializar BLE
  if (!BLE.begin()) {
    while (1);
  }

  // Nombre con el que aparecerá en Python
  BLE.setLocalName("PosturaBLE");
  BLE.setDeviceName("PosturaBLE");
  BLE.setAdvertisedService(postureService);

  postureService.addCharacteristic(accelCharacteristic);
  BLE.addService(postureService);

  // Empezar a anunciarse
  BLE.advertise();
}

void loop() {
  BLEDevice central = BLE.central();

  // Cuando el PC se conecta por Bluetooth
  if (central) {
    digitalWrite(LED_BUILTIN, HIGH); // LED encendido = Conectado

    while (central.connected()) {
      unsigned long currentMillis = millis();

      if (currentMillis - lastSampleTime >= SAMPLE_INTERVAL_MS) {
        lastSampleTime = currentMillis;

        float x, y, z;
        if (IMU.accelerationAvailable()) {
          IMU.readAcceleration(x, y, z);

          // Convertir de G a m/s^2 (Edge Impulse trabaja por estándar en m/s^2)
          float accelData[3] = {
            x * 9.80665f,
            y * 9.80665f,
            z * 9.80665f
          };

          // Enviar los 12 bytes por notificación BLE
          accelCharacteristic.writeValue((byte*)accelData, sizeof(accelData));
        }
      }
    }

    // Al desconectarse
    digitalWrite(LED_BUILTIN, LOW);
  }
}