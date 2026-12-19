# Protocolo do receptor ShanWan Twin (USB `20bc:5500`)

> **Status:** o formato declarado pelo descritor foi **confirmado por captura real**
> (§7: 2 sessões, kernel 7.3.6-arch1-2, ~4200 relatórios, 0 erros de decodificação).

## 1. Fontes de evidência

| Evidência | Origem | Status |
|---|---|---|
| 3 interfaces HID, endpoints IN `0x81`/`0x82`/`0x83`, 64 bytes, intervalo 10 | `lsusb -v` do usuário | comprovado |
| Descritor de 123 bytes das interfaces 0 e 1 (idênticos) | `lsusb -v` / sysfs | comprovado; está em `tests/fixtures/descriptor_if0.hex` |
| Descritor de 101 bytes da interface 2 | só o tamanho é conhecido | conteúdo **não capturado** |
| `hid_betopff` faz bind, cria `event*`/`js*`, mas não sai nenhum evento | observação do usuário | comprovado |
| Projeto de referência (dispositivo `2563:0555`) | código-fonte | outro dispositivo, outro formato (§4) |

## 2. O descritor das interfaces 0 e 1

Decodificado por `hid_descriptor.py` (e pelo teste `test_real_descriptor_layout`):

```
Usage Page (Generic Desktop) / Usage (Gamepad) / Collection (Application)
  15 × 1 bit   Button 1..15                       Input (Data,Var,Abs)
   1 × 1 bit   padding                            Input (Const)
   1 × 4 bits  Hat Switch, logical 0..7,           Input (Data,Var,Abs,Null State)
               physical 0..315, unit = graus
   1 × 4 bits  padding                            Input (Const)
   4 × 8 bits  X, Y, Z, Rz, logical 0..255        Input (Data,Var,Abs)
   2 × 8 bits  Simulation: Brake (0xC5), Accelerator (0xC4), 0..255
   4 × 8 bits  LED page 0x43..0x46                Output (Data,Var,Abs,Volatile)
End Collection
```

Nenhum item `Report ID` (`0x85`) aparece. Consequências comprovadas pelo descritor:

* **Relatório de entrada: 9 bytes, sem byte de Report ID.**
* **Relatório de saída: 4 bytes** (o `hid_betopff` usa esses campos para os motores de vibração).
* Cada interface descreve **um único gamepad**. O descritor não prevê multiplexar dois
  controles no mesmo relatório.

Layout dos bytes do relatório de entrada:

| Byte | Bits | Conteúdo |
|---|---|---|
| 0 | 0–7 | botões 1–8 (bit 0 = botão 1) |
| 1 | 0–6 | botões 9–15; bit 7 = padding |
| 2 | 0–3 | hat: 0 = cima, sentido horário de 45 em 45°; fora de 0..7 = solto (*null state*) |
| 2 | 4–7 | padding |
| 3 | | X |
| 4 | | Y |
| 5 | | Z |
| 6 | | Rz |
| 7 | | Brake |
| 8 | | Accelerator |

O decodificador não fixa esses offsets no código: eles são recalculados a partir do
descritor que o kernel publica em `/sys/class/hidraw/hidrawN/device/report_descriptor`.
Se uma revisão do receptor publicar outro descritor, o layout acompanha.

## 3. Identificação dos controles

**[HIPÓTESE forte, derivada do descritor]**
* Interface 0 = controle 1 e interface 1 = controle 2: duas coleções Gamepad idênticas, cada uma no
  seu endpoint.
* Interface 2 (consumer control / botões extras) não carrega os gamepads.

O driver segue essa hipótese e ignora interfaces cujo descritor não tenha uma coleção
Gamepad/Joystick. Isso é decidido pelo conteúdo do descritor, não pelo número da interface.
A captura confirma ou refuta isso:
* `twin-gamepad capture` grava todas as interfaces ao mesmo tempo.
* `twin-gamepad analyze` aponta se o byte 0 alterna entre poucos valores, um indício de multiplexação.

Qual controle físico cai em qual interface depende do pareamento: o LED do controle deve indicar
P1 ou P2. Isso ainda não foi verificado.

## 4. Comparação com o projeto de referência (`2563:0555`)

O script `shanwan-joystick.py` (Python 2.7):

* lê blocos de 32 bytes de um único hidraw;
* usa o byte 0 como ID do controle (1 ou 2) e blocos de 8 bytes por controle;
* nos blocos: +1/+2 = analógico direito, +3/+4 = analógico esquerdo, +5 = hat (nibble baixo,
  15 = solto) mais os botões 1–4 (nibble alto), +6 = botões 5–12;
* não faz nenhuma escrita/inicialização no dispositivo;
* cria os gamepads com `python-uinput`, usando os códigos `BTN_TRIGGER..BTN_BASE6`;
* tem um bug no botão 8: a liberação testa `& 5`, o pressionamento testa `& 8`.

**Conclusão:** esse formato **não** é compatível com o descritor do `20bc:5500`. Aqui não há Report
ID, o relatório tem 9 bytes, os botões vêm antes do hat e os eixos vêm depois. Também não existe
o byte de ID de controle. Por isso o código de referência não foi portado. Só a arquitetura foi
aproveitada (hidraw → decodificação → uinput, um dispositivo virtual por controle).

## 5. Por que o `hid_betopff` não gera eventos? **[RESOLVIDO 2026-12-19]**

**Causa comprovada no hardware:** o firmware do receptor só envia relatórios em *qualquer*
interface se o endpoint de interrupção da **interface 2** (`0x83`) também estiver sendo lido.

| Interfaces abertas (hidraw) | Relatórios em 3 s |
|---|---|
| if0 + if1 | 0 / 0 |
| if0 + if1 + if2 | 89 / 89 / 87 |
| if0 | 0 |

O kernel não cria dispositivo de input para a interface 2 (`no output reports found`, só
hidraw). Por isso ninguém lê essa interface e o receptor fica mudo, mesmo com os nós `event`
abertos. O driver mantém a interface 2 aberta e descarta o que ela envia (`service.aux`). As
ferramentas fazem o mesmo.

Hipóteses consideradas antes da comprovação:

O `hid_betopff` só adiciona force-feedback. A conversão de relatórios em eventos é feita pelo
`hid-input` genérico, com base no mesmo descritor. Se o receptor enviasse relatórios no formato
declarado, o kernel já geraria eventos. Mesmo relatórios curtos são completados com zeros pelo
`hid-core`. Logo, uma destas hipóteses deve valer:

| # | Hipótese | Como distinguir |
|---|---|---|
| H1 | O receptor não envia nada (ou só relatórios constantes) até receber alguma inicialização ou troca de modo | `capture` sem nenhuma linha ou com o relatório sempre igual; `scripts/usbmon-capture.sh` sem tráfego `Ii` |
| H2 | Os dados chegam por outra interface (ex.: interface 2) ou com outro formato | `capture` mostra variação em outro `hidrawN`; `analyze` mostra tamanho ≠ 9 ou erros de decodificação |
| H3 | Os controles não estão pareados/ativos (LED piscando; precisa apertar HOME) | LEDs dos controles; `capture` enquanto pareia |
| H4 | O Windows envia um comando de inicialização (SET_REPORT/feature/output) que o Linux não envia | capturar no Windows com USBPcap + Wireshark e comparar os *control transfers* com o Linux |

`twin-gamepad write` permite reproduzir no Linux um relatório de saída observado no Windows
(H4). Isso só é feito sob comando explícito: o driver nunca escreve no dispositivo.

## 6. Procedimento de descoberta

```bash
# 0. fotografia do sistema (descritores, drivers, permissões)
sudo ./scripts/twin-gamepad diagnose -o diag.txt

# 1. tráfego USB bruto, abaixo do HID (responde H1)
sudo ./scripts/usbmon-capture.sh 15 usbmon.txt

# 2. relatórios por interface, com anotações (digite o texto + ENTER durante a captura)
sudo ./scripts/twin-gamepad capture --duration 60 --markers -o tests/fixtures/captures/sessao1.jsonl
#    sugestão de roteiro: repouso 5 s; controle 1: cada botão em sequência, direcional
#    nas 8 direções, analógicos nos 4 extremos, gatilhos; repetir para o controle 2;
#    depois os dois ao mesmo tempo.

# 3. análise offline (bytes que variam, bits, decodificação pelo descritor)
./scripts/twin-gamepad analyze tests/fixtures/captures/sessao1.jsonl
```

As capturas salvas em `tests/fixtures/captures/` passam a ser testes de regressão
automaticamente (`tests/test_real_captures.py`).

## 7. Resultados das capturas reais (2026-12-19)

Sessões `sessao1` e `sessao2`, com o receptor no Arch Linux e o `hid_betopff` associado.

| Item | Resultado | Status |
|---|---|---|
| Interface 0 | controle 1, relatórios de 9 bytes, ~27,7/s mesmo em repouso | **confirmado** |
| Interface 1 | controle 2, mesmo formato (na sessao1 ficou constante, controle não usado) | **confirmado** |
| Interface 2 | relatório de 4 bytes, sempre `02 00 00 00` (byte 0 = Report ID 2, provavelmente) | sem dados úteis |
| Multiplexação | não há: o byte 0 só varia com os botões | **confirmado** |
| Repouso | `00 00 0f 80 80 80 80 00 00` | **confirmado** |
| Botões | os bits dos bytes 0–1 seguem o descritor. Nos 2 controles foram vistos 1, 2, 4, 5 e 7–15 (13 botões). Os bits dos botões 3 e 6 nunca mudaram | 3 e 6 provavelmente não existem fisicamente |
| Hat | valores 0, 2, 3, 4 e 6 vistos; `0x0f` = solto | **confirmado** |
| X, Z, Rz (e Y no controle 2) | variam, mas só assumem `00`, `80` e `ff` | **[ABERTO]** modo digital? ver abaixo |
| Brake / Accelerator (bytes 7–8) | sempre 0 nos dois controles | não usados; L2/R2 chegam como botões |
| Nós `event` do `hid_betopff` sem eventos | os dados chegam ao hidraw no formato declarado, então o kernel deveria gerar eventos | não investigado (provável controle não pareado no teste original) |

**Analógicos com só 3 valores.** Em ~1700 relatórios, nenhum eixo teve valor intermediário. Isso
indica que os analógicos estão em modo digital. Em controles ShanWan esse modo costuma alternar
pelo botão ANALOG/MODE, o que muda o LED. Precisa de uma captura com o modo analógico ativo e
movimentos lentos.

Perfil `twin` (`--mapping twin`), derivado destes dados: botões do perfil `kernel`, Z/Rz →
`ABS_RX/ABS_RY`, Brake/Accelerator removidos. Que o analógico direito é Z/Rz segue a convenção
HID, mas não foi isolado com anotações na captura.

### Teste do driver no hardware (2026-12-19, 40 s, `run --dry-run --mapping twin`)

* 2201 relatórios, 0 inválidos, 600 eventos. P1 e P2 geram eventos independentes e simultâneos.
* Nos dois controles: `BTN_SOUTH/EAST/NORTH/WEST`, `BTN_TL/TR/TL2/TR2`, `BTN_SELECT/START`,
  `ABS_HAT0X/Y` (−1/0/1) e `ABS_X/Y/RX/RY`, estes só com 0/128/255. O modo analógico continua
  sem confirmação.
* Neste teste não apareceram `BTN_MODE` nem `BTN_THUMBL/R` (botões 13–15).

### Teste final com `evtest` (serviço instalado, `--mapping twin`)

* P1 (`event18`) e P2 (`event19`): 110 e 168 eventos de botão, 105 e 109 de eixo.
* Nos dois controles: `BTN_SOUTH/EAST/NORTH/WEST`, `BTN_TL/TR/TL2/TR2`, `BTN_SELECT/START`,
  `BTN_MODE` e o direcional.
* `BTN_THUMBL/R` não apareceram, provavelmente porque L3 e R3 não foram pressionados (os botões
  14 e 15 aparecem nas capturas). Os analógicos continuam só com 0/128/255.

### Instabilidade da porta USB

Às 13:16–13:18 o kernel registrou ~110 ciclos de `usb5-port2: disabled by hub (EMI?)` e
desconexão. É um problema elétrico ou de porta, não do driver. O driver detecta cada queda
(`EIO`) e reconecta sozinho.
