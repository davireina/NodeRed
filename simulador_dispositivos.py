"""
Simulador de múltiplos dispositivos IoT publicando via MQTT.

Cada dispositivo roda em sua própria thread e publica:
  - leituras periódicas (temperatura, umidade, etc.) com QoS 1
  - status online/offline (LWT + retain)
  - estado dos atuadores (luz/ar-condicionado) com retain

Estrutura de tópicos:
  casa/{ambiente}/{tipo}/leitura      -> publicações de sensores
  casa/{ambiente}/dispositivo/status  -> ONLINE/OFFLINE (LWT + retain)
  casa/{ambiente}/{atuador}/estado    -> estado atual do atuador (retain)
  casa/{ambiente}/{atuador}/comando   -> recebe comandos do Node-RED

Payloads em JSON para facilitar parsing no Node-RED.
"""
import json
import random
import threading
import time
from datetime import datetime

import paho.mqtt.client as mqtt

BROKER = "test.mosquitto.org"
PORT = 1883
BASE = "casa"

# Definição dos dispositivos (ambiente -> sensores e atuadores)
DISPOSITIVOS = {
    "sala": {
        "sensores": {
            "temperatura": {"min": 20.0, "max": 28.0, "unidade": "C"},
            "umidade":     {"min": 40.0, "max": 70.0, "unidade": "%"},
            "luminosidade":{"min": 350,  "max": 800,  "unidade": "lux"},
        },
        "atuadores": ["luz"],
    },
    "cozinha": {
        "sensores": {
            "temperatura": {"min": 22.0, "max": 32.0, "unidade": "C"},
            "umidade":     {"min": 35.0, "max": 65.0, "unidade": "%"},
            "gas":         {"min": 0,    "max": 30,   "unidade": "ppm"},
        },
        "atuadores": [],
    },
    "quarto": {
        "sensores": {
            "temperatura": {"min": 18.0, "max": 26.0, "unidade": "C"},
            "umidade":     {"min": 45.0, "max": 65.0, "unidade": "%"},
        },
        "atuadores": ["ar_condicionado"],
    },
}

INTERVALO_PUBLICACAO = 3  # segundos entre leituras


def topico_status(ambiente):       return f"{BASE}/{ambiente}/dispositivo/status"
def topico_leitura(ambiente, tipo): return f"{BASE}/{ambiente}/{tipo}/leitura"
def topico_estado(ambiente, atu):   return f"{BASE}/{ambiente}/{atu}/estado"
def topico_comando(ambiente, atu):  return f"{BASE}/{ambiente}/{atu}/comando"


def gerar_leitura(config, ajuste=0.0):
    valor = random.uniform(config["min"], config["max"]) + ajuste
    valor = max(min(valor, config["max"]), config["min"])
    valor = round(valor, 2)
    return {
        "valor": valor,
        "unidade": config["unidade"],
        "timestamp": datetime.now().isoformat(timespec="seconds"),
    }


class Dispositivo(threading.Thread):
    def __init__(self, ambiente, config):
        super().__init__(daemon=True, name=f"dev-{ambiente}")
        self.ambiente = ambiente
        self.sensores = config["sensores"]
        self.atuadores = config["atuadores"]
        self.estado_atuadores = {a: "OFF" for a in self.atuadores}
        self.client_id = f"dispositivo-{ambiente}-{random.randint(1000,9999)}"
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=self.client_id)

        # LWT: se cair, broker publica OFFLINE em retain
        self.client.will_set(
            topic=topico_status(ambiente),
            payload=json.dumps({"estado": "OFFLINE", "ambiente": ambiente}),
            qos=1, retain=True,
        )

        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_comando

    def _on_connect(self, client, userdata, flags, rc, properties=None):
        if rc != 0:
            print(f"[{self.ambiente}] falha de conexão rc={rc}")
            return
        print(f"[{self.ambiente}] conectado como {self.client_id}")

        # Publica ONLINE com retain
        client.publish(
            topico_status(self.ambiente),
            json.dumps({"estado": "ONLINE", "ambiente": self.ambiente}),
            qos=1, retain=True,
        )

        # Publica estado inicial de cada atuador (retain)
        for atu in self.atuadores:
            client.publish(
                topico_estado(self.ambiente, atu),
                json.dumps({"estado": self.estado_atuadores[atu]}),
                qos=1, retain=True,
            )
            client.subscribe(topico_comando(self.ambiente, atu), qos=1)

    def _on_comando(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
            comando = str(payload.get("comando", "")).upper()
        except (json.JSONDecodeError, AttributeError):
            comando = msg.payload.decode("utf-8").strip().upper()

        # extrai atuador do tópico: casa/{ambiente}/{atuador}/comando
        atu = msg.topic.split("/")[2]
        if atu not in self.atuadores or comando not in ("ON", "OFF"):
            print(f"[{self.ambiente}] comando inválido em {msg.topic}: {msg.payload!r}")
            return

        self.estado_atuadores[atu] = comando
        print(f"[{self.ambiente}] {atu} -> {comando}")

        client.publish(
            topico_estado(self.ambiente, atu),
            json.dumps({"estado": comando, "ambiente": self.ambiente,
                        "atuador": atu,
                        "timestamp": datetime.now().isoformat(timespec="seconds")}),
            qos=1, retain=True,
        )

    def run(self):
        self.client.connect(BROKER, PORT, keepalive=30)
        self.client.loop_start()
        try:
            while True:
                for tipo, cfg in self.sensores.items():
                    ajuste = 0.0
                    if tipo == "temperatura" and self.estado_atuadores.get("ar_condicionado") == "ON":
                        # Ar-condicionado ligado tende a reduzir a temperatura medida.
                        ajuste = -random.uniform(1.5, 3.5)
                    elif tipo == "luminosidade" and self.estado_atuadores.get("luz") == "ON":
                        # Luz ligada aumenta significativamente a luminosidade.
                        ajuste = random.uniform(200, 300)
                    leitura = gerar_leitura(cfg, ajuste=ajuste)
                    leitura["ambiente"] = self.ambiente
                    leitura["tipo"] = tipo
                    self.client.publish(
                        topico_leitura(self.ambiente, tipo),
                        json.dumps(leitura),
                        qos=1, retain=True,
                    )
                time.sleep(INTERVALO_PUBLICACAO)
        finally:
            self.client.loop_stop()
            self.client.disconnect()


def main():
    print("=" * 60)
    print("Simulador IoT - múltiplos dispositivos")
    print(f"Broker: {BROKER}:{PORT}")
    print(f"Ambientes: {', '.join(DISPOSITIVOS)}")
    print("Ctrl+C para encerrar")
    print("=" * 60)

    threads = [Dispositivo(amb, cfg) for amb, cfg in DISPOSITIVOS.items()]
    for t in threads:
        t.start()
        time.sleep(0.3)  # evita conexões simultâneas no broker público

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nEncerrando simulador (LWT será disparado pelos dispositivos).")


if __name__ == "__main__":
    main()
