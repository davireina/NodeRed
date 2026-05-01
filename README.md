# Desafio MQTT + Node-RED

Integração de múltiplos dispositivos IoT simulados publicando via MQTT, com Node-RED fazendo a **orquestração, visualização e controle**. Os atuadores influenciam realisticamente o comportamento dos sensores.

---

## Arquitetura

```
┌──────────────────────────┐       ┌──────────────────┐       ┌──────────────────────────┐
│ simulador_dispositivos.py│       │  Eclipse         │       │  Node-RED  (FlowFuse)    │
│                          │       │  Mosquitto       │       │                          │
│  - sala     (3 sensores) │  pub  │                  │  sub  │  - subscribe wildcards   │
│  - cozinha  (3 sensores) │ ────► │ test.mosquitto   │ ────► │  - parse + roteamento    │
│  - quarto   (2 sensores) │       │  .org:1883       │       │  - dashboard (gauge,     │
│                          │ ◄──── │                  │ ◄──── │    chart, switch, toast) │
│  - atuadores: luz/AC     │  cmd  │                  │  cmd  │  - controle remoto       │
└──────────────────────────┘       └──────────────────┘       └──────────────────────────┘
```

### Dispositivos e sensores

| Ambiente | Sensores | Atuadores | Comportamento |
|---|---|---|---|
| **Sala** | Temperatura, Umidade, Luminosidade | Luz | Luz ON: +200-300 lux na luminosidade |
| **Cozinha** | Temperatura, Umidade, Gás | — | Nenhum atuador |
| **Quarto** | Temperatura, Umidade | Ar-condicionado | AC ON: -1.5 a 3.5°C na temperatura |

### Decisões de projeto

| Decisão | Por quê |
|---|---|
| **Tópicos hierárquicos** `casa/{ambiente}/{tipo}/{ação}` | Permite assinaturas por wildcard (`casa/+/temperatura/leitura`) e mantém o domínio (ambiente) separado da função (tipo de sinal). |
| **Payload em JSON** com `valor`, `unidade`, `timestamp`, `ambiente` | O Node-RED parseia direto (`datatype: json`) e o mesmo payload serve para gauge, chart e debug sem reescrever lógica. |
| **QoS 1** em tudo | Telemetria de comando/status não pode se perder; QoS 2 seria caro demais para leituras a cada 3s. |
| **Retain em status, estado de atuador e leituras** | Quando o Node-RED conecta (ou recarrega o flow), recebe o último valor conhecido imediatamente — dashboard não fica em branco. |
| **LWT** em `casa/{ambiente}/dispositivo/status` | Se um simulador cair, o broker publica `OFFLINE` automaticamente; o Node-RED dispara um toast vermelho. |
| **`decouple: true`** nos `ui_switch` | O switch reflete o estado real publicado pelo dispositivo (eco no `…/estado`), não apenas a ação local — assim duas abas do dashboard ficam sincronizadas. |
| **Comando separado de estado** (`/comando` vs `/estado`) | Comando é fire-and-forget (sem retain) vindo do Node-RED; estado é o "ground truth" publicado pelo dispositivo (com retain) — evita loops e mantém o estado autoritativo na ponta. |
| **Atuadores afetam sensores** | Luz ligada aumenta luminosidade; AC ligado reduz temperatura — comportamento realista que valida o controle. |

---

## Estrutura de tópicos

| Tópico | Direção | QoS | Retain | Descrição |
|---|---|---|---|---|
| `casa/{ambiente}/{tipo}/leitura`           | dispositivo → broker | 1 | sim | Leitura periódica de sensor (temperatura, umidade, luminosidade, gás) |
| `casa/{ambiente}/dispositivo/status`       | dispositivo → broker | 1 | sim | `ONLINE`/`OFFLINE` — `OFFLINE` vem do **LWT** se o cliente cair |
| `casa/{ambiente}/{atuador}/estado`         | dispositivo → broker | 1 | sim | Estado real do atuador após executar o comando |
| `casa/{ambiente}/{atuador}/comando`        | Node-RED → dispositivo | 1 | não | Comando `ON`/`OFF` enviado pelo dashboard |

**Ambientes**: `sala`, `cozinha`, `quarto` · **Atuadores**: `luz` (sala), `ar_condicionado` (quarto)

---

## Como executar

### 1. Pré-requisitos

```bash
pip install paho-mqtt
```

E acesso ao broker público `test.mosquitto.org:1883` (ou aponte para um broker local trocando `BROKER` no `simulador_dispositivos.py`).

### 2. Subir o simulador

```bash
python3 simulador_dispositivos.py
```

Saída esperada:
```
[sala]    conectado como dispositivo-sala-1234
[cozinha] conectado como dispositivo-cozinha-5678
[quarto]  conectado como dispositivo-quarto-9012
```

### 3. Importar o flow no Node-RED (FlowFuse ou local)

1. No Node-RED → menu (canto superior direito) → **Import**.
2. Cole o conteúdo de [flow.json](flow.json) ou selecione o arquivo.
3. Confirme o broker `test.mosquitto.org` (já configurado no flow).
4. **Deploy**.
5. Abra o dashboard: `https://<seu-host>/ui` (no Node-RED local: `http://localhost:1880/ui`).

> Os nós usam `node-red-dashboard` (clássico). Se não estiver instalado: **Manage palette → Install → `node-red-dashboard`**.

### 4. Demonstração

- **Dados chegando**: gauges de temperatura, umidade, luminosidade (sala) e gás (cozinha) começam a oscilar; o gráfico de tendências mostra as 3 séries de temperatura e umidade.
- **Controle com impacto real**: 
  - Clicar no switch `Luz` (sala) publica em `casa/sala/luz/comando`. O simulador recebe, atualiza o atuador e republica em `casa/sala/luz/estado` (retain). **O impacto é imediato**: luminosidade sobe +200-300 lux (passa de ~425 lux para ~625 lux).
  - Clicar no switch `Ar-condicionado` (quarto) publica em `casa/quarto/ar_condicionado/comando`. O simulador recebe, atualiza o atuador e republica em `casa/quarto/ar_condicionado/estado` (retain). **O impacto é imediato**: temperatura cai -1.5 a 3.5°C.
  - O switch só "trava" no novo estado quando o eco volta — feedback real, não otimista.
- **LWT**: matar o simulador com `Ctrl+C` faz o broker publicar `OFFLINE` em `casa/{ambiente}/dispositivo/status`. O Node-RED mostra na seção **Status dos dispositivos** e dispara um toast vermelho.
- **Retain**: recarregar o dashboard ou redeployar o flow já mostra o último valor de cada sensor sem precisar esperar uma nova publicação.
- **Alerta gás**: quando a leitura de gás passa de 25 ppm, um toast vermelho aparece no canto superior direito.

---

## Layout do dashboard

```
┌───────────────── Casa Inteligente ─────────────────┐
│ ┌─ Sala ──────────┐ ┌─ Cozinha ───────┐            │
│ │ Temp (gauge)    │ │ Temp (gauge)    │            │
│ │ Umid (gauge)    │ │ Umid (gauge)    │            │
│ │ Lum  (gauge)    │ │ Gas  (gauge)    │            │
│ │ [switch] Luz    │ │                 │            │
│ └─────────────────┘ └─────────────────┘            │
│                                                     │
│ ┌─ Quarto ────────┐ ┌─ Status ────────┐            │
│ │ Temp (gauge)    │ │ Sala:    ONLINE │            │
│ │ Umid (gauge)    │ │ Cozinha: ONLINE │            │
│ │ [switch] AC     │ │ Quarto:  ONLINE │            │
│ │                 │ │                 │            │
│ └─────────────────┘ └─────────────────┘            │
│                                                     │
│ ┌─ Tendências ─────────────────────────────────┐   │
│ │   Temperaturas (line chart, 3 séries, 15min) │   │
│ │   Umidades     (line chart, 3 séries, 15min) │   │
│ └──────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────┘
```

---

## Arquivos

- [simulador_dispositivos.py](simulador_dispositivos.py) — múltiplos dispositivos (sala/cozinha/quarto) em threads, com LWT, retain e atuadores.
- [flow.json](flow.json) — flow do Node-RED pronto para importar (broker, dashboard, controles).
- [README.md](README.md) — este arquivo.
