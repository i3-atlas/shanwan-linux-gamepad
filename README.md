# twin-gamepad-linux

**🇧🇷 [Português](#-português) · 🇺🇸 [English](#-english)**

> 🤖 **Projeto desenvolvido por IA / AI-developed project**  
> Este projeto foi desenvolvido com IA. Use com cautela. / This project was developed with AI. Use with caution.

---

## 🇧🇷 Português

### O que é

Driver em espaço de usuário que faz o **ShanWan Twin Gamepad** funcionar no Linux. São dois controles sem fio ligados a um único receptor USB.

No Linux o kernel reconhece o receptor (driver `hid_betopff`), mas **nenhum botão gera eventos**.
Este módulo:

1. encontra o receptor;
2. lê os relatórios HID brutos via `hidraw`;
3. decodifica botões, direcional e analógicos;
4. separa os dois controles;
5. cria **dois gamepads virtuais** via `uinput` (`Twin Gamepad P1` e `Twin Gamepad P2`), que funcionam com `evtest`, jogos e Steam.

**Por que o kernel não funciona sozinho:** o firmware do receptor só envia os dados dos
controles enquanto a **interface USB 2** também está sendo lida. O kernel não lê essa interface,
então o receptor fica em silêncio. O driver mantém essa interface aberta.
Detalhes em [docs/protocol.md](docs/protocol.md).

### Hardware suportado

| Item | Especificação |
|---|---|
| Produto | ShanWan Twin Gamepad (2 controles sem fio 2.4 GHz + 1 receptor USB) |
| Fabricante | ShenZhen ShanWan Technology Co., Ltd. |
| USB VID:PID | `20bc:5500` |
| Nome USB / HID | "Frostbite controller" / "Twin USB Joystick" |
| Interfaces USB | 3 interfaces HID: **0 = controle 1**, **1 = controle 2**, 2 = auxiliar (precisa ser lida) |
| Relatório de cada controle | 9 bytes, sem Report ID, ~28 relatórios/s mesmo em repouso |
| Botões | 13 físicos: A, B, X, Y, L1, R1, L2, R2, Select, Start, Home, L3, R3 (L2/R2 são digitais) |
| Direcional | hat de 8 direções |
| Analógicos | 2 (esquerdo X/Y, direito Z/Rz). Nos testes só apareceram os valores 0/128/255 |
| Vibração | não suportada por este driver |

### Status

| | |
|---|---|
| Dois controles simultâneos | ✅ testado no hardware (Arch Linux, kernel 7.3) |
| `evtest` | ✅ |
| Reconexão do receptor | ✅ |
| Steam / jogos | ⚠️ ainda não testado |
| Analógicos com valores intermediários | ⚠️ não observado (possível modo digital) |

### Requisitos

* Arch Linux (ou outra distribuição com systemd e udev)
* Python ≥ 3.11. Não há dependências externas.
* Módulo do kernel `uinput`

```bash
sudo pacman -S --needed python evtest
```

### Passo a passo

**1. Baixe o projeto e entre na pasta**
```bash
cd twin-gamepad-linux
```

**2. Conecte o receptor e ligue os dois controles**

Confira se o receptor foi detectado:
```bash
./scripts/twin-gamepad list
```
O esperado é ver 3 interfaces: duas `[gamepad, 9-byte reports]` e uma `[not a gamepad]`.

**3. (Opcional) Teste antes de instalar**
```bash
sudo ./scripts/twin-gamepad run --mapping twin -v
```
Em outro terminal, rode `sudo evtest`, escolha **Twin Gamepad P1** e aperte botões.
Encerre o driver com `Ctrl+C`.

**4. Instale como serviço**
```bash
sudo ./scripts/install.sh
```
O script mostra tudo o que vai fazer e pede confirmação. Ele:
* copia o driver para `/opt/twin-gamepad` e cria o comando `twin-gamepad`;
* cria o usuário de sistema `twin-gamepad` (o serviço **não** roda como root);
* instala regras udev que valem **só** para `20bc:5500`;
* habilita o serviço `twin-gamepad.service`, que sobe sozinho quando o receptor é conectado.

**5. Escolha o perfil de mapeamento recomendado**
```bash
echo 'TWIN_GAMEPAD_ARGS=--mapping twin' | sudo tee /etc/twin-gamepad/twin-gamepad.conf
sudo systemctl restart twin-gamepad
```

**6. Verifique**
```bash
systemctl status twin-gamepad
journalctl -u twin-gamepad -f       # deve mostrar "player 1 <- ..." e "player 2 <- ..."
sudo evtest                          # escolha Twin Gamepad P1 / P2
```

**Desinstalar:** `sudo ./scripts/uninstall.sh`

### Mapeamento de botões

| Perfil | Uso |
|---|---|
| `twin` (recomendado) | gerado a partir de capturas reais: analógico direito → `ABS_RX/RY`, L2/R2 como botões |
| `kernel` | mesmos códigos que o kernel geraria (padrão) |
| `standard` | variação voltada a SDL, com gatilhos analógicos |

Para criar um mapeamento próprio:
```bash
sudo ./scripts/twin-gamepad map -o mapping.toml
sudo cp mapping.toml /etc/twin-gamepad/
echo 'TWIN_GAMEPAD_ARGS=--mapping /etc/twin-gamepad/mapping.toml' | sudo tee /etc/twin-gamepad/twin-gamepad.conf
sudo systemctl restart twin-gamepad
```

### Ferramentas de diagnóstico

| Comando | Função |
|---|---|
| `twin-gamepad list` | lista receptores e interfaces |
| `twin-gamepad diagnose` | relatório completo (descritores, drivers, permissões) |
| `twin-gamepad capture -d 30 -o arquivo.jsonl` | grava relatórios brutos em hexadecimal |
| `twin-gamepad analyze arquivo.jsonl` | analisa uma captura (bytes e bits que mudam) |
| `twin-gamepad monitor` | mostra o estado decodificado ao vivo |
| `scripts/usbmon-capture.sh` | tráfego USB bruto, abaixo da camada HID |

Sem instalar, use `./scripts/twin-gamepad <comando>` (com `sudo` para acessar o hardware).

### Solução de problemas

| Sintoma | Solução |
|---|---|
| Gamepads aparecem, mas sem eventos | confira se o log mostra `hidraw... (if2): kept open and drained`; versões antigas não liam a interface 2 |
| `disabled by hub (EMI?)` no `dmesg`, receptor caindo | problema elétrico ou de porta: use outra porta USB 2.0 traseira, longe de portas USB 3 e de adaptadores Wi-Fi, ou um cabo extensor |
| Jogo enxerga 4 controles | a regra `71-twin-gamepad-hide-kernel-nodes.rules` (instalada por padrão) esconde os nós mudos do kernel |
| `no permission to open /dev/hidrawN` | use `sudo` ou instale as regras udev (passo 4) |
| `cannot open /dev/uinput` | `sudo modprobe uinput` |

### Segurança e privacidade

* Serviço sem root, sem rede e sem capabilities, com sandbox do systemd (`DevicePolicy=closed`).
* As regras udev valem só para o VID:PID deste receptor.
* Nenhum módulo do kernel é desativado ou colocado em blacklist. Tudo é revertido com `uninstall.sh`.
* O driver só **lê** o dispositivo. Nada é enviado ao receptor, exceto pelo comando manual `twin-gamepad write`.

---

## 🇺🇸 English

### What it is

A userspace driver that makes the **ShanWan Twin Gamepad** work on Linux. It is a set of two wireless controllers sharing one USB receiver.

On Linux the kernel recognizes the receiver (`hid_betopff` driver), but **no button ever produces events**.
This module:

1. finds the receiver;
2. reads raw HID reports through `hidraw`;
3. decodes buttons, D-pad and sticks;
4. separates the two controllers;
5. creates **two virtual gamepads** through `uinput` (`Twin Gamepad P1` and `Twin Gamepad P2`), which work with `evtest`, games and Steam.

**Why the kernel alone does not work:** the receiver firmware only sends controller data while
**USB interface 2** is also being read. The kernel never reads that interface, so the receiver
stays silent. This driver keeps that interface open.
Details in [docs/protocol.md](docs/protocol.md) (Portuguese).

### Supported hardware

| Item | Specification |
|---|---|
| Product | ShanWan Twin Gamepad (2 wireless 2.4 GHz controllers + 1 USB receiver) |
| Manufacturer | ShenZhen ShanWan Technology Co., Ltd. |
| USB VID:PID | `20bc:5500` |
| USB / HID name | "Frostbite controller" / "Twin USB Joystick" |
| USB interfaces | 3 HID interfaces: **0 = controller 1**, **1 = controller 2**, 2 = auxiliary (must be read) |
| Report per controller | 9 bytes, no Report ID, ~28 reports/s even when idle |
| Buttons | 13 physical: A, B, X, Y, L1, R1, L2, R2, Select, Start, Home, L3, R3 (L2/R2 are digital) |
| D-pad | 8-way hat |
| Sticks | 2 (left X/Y, right Z/Rz). Only 0/128/255 values were observed in testing |
| Rumble | not supported by this driver |

### Status

| | |
|---|---|
| Two controllers at the same time | ✅ tested on hardware (Arch Linux, kernel 7.3) |
| `evtest` | ✅ |
| Receiver reconnection | ✅ |
| Steam / games | ⚠️ not tested yet |
| Sticks with intermediate values | ⚠️ not observed (possible digital mode) |

### Requirements

* Arch Linux (or any distribution with systemd and udev)
* Python ≥ 3.11. No third-party dependencies.
* `uinput` kernel module

```bash
sudo pacman -S --needed python evtest
```

### Step by step

**1. Get the project and enter its folder**
```bash
cd twin-gamepad-linux
```

**2. Plug in the receiver and turn both controllers on**

Check that the receiver is detected:
```bash
./scripts/twin-gamepad list
```
You should see 3 interfaces: two `[gamepad, 9-byte reports]` and one `[not a gamepad]`.

**3. (Optional) Test before installing**
```bash
sudo ./scripts/twin-gamepad run --mapping twin -v
```
In another terminal, run `sudo evtest`, pick **Twin Gamepad P1** and press buttons.
Stop the driver with `Ctrl+C`.

**4. Install as a service**
```bash
sudo ./scripts/install.sh
```
The script lists every action and asks for confirmation. It:
* copies the driver to `/opt/twin-gamepad` and creates the `twin-gamepad` command;
* creates the `twin-gamepad` system user (the service does **not** run as root);
* installs udev rules that match **only** `20bc:5500`;
* enables `twin-gamepad.service`, which starts automatically when the receiver is plugged in.

**5. Select the recommended mapping profile**
```bash
echo 'TWIN_GAMEPAD_ARGS=--mapping twin' | sudo tee /etc/twin-gamepad/twin-gamepad.conf
sudo systemctl restart twin-gamepad
```

**6. Verify**
```bash
systemctl status twin-gamepad
journalctl -u twin-gamepad -f       # should show "player 1 <- ..." and "player 2 <- ..."
sudo evtest                          # pick Twin Gamepad P1 / P2
```

**Uninstall:** `sudo ./scripts/uninstall.sh`

### Button mapping

| Profile | Use |
|---|---|
| `twin` (recommended) | built from real captures: right stick → `ABS_RX/RY`, L2/R2 as buttons |
| `kernel` | same codes the kernel would produce (default) |
| `standard` | SDL-oriented variant with analog triggers |

To create your own mapping:
```bash
sudo ./scripts/twin-gamepad map -o mapping.toml
sudo cp mapping.toml /etc/twin-gamepad/
echo 'TWIN_GAMEPAD_ARGS=--mapping /etc/twin-gamepad/mapping.toml' | sudo tee /etc/twin-gamepad/twin-gamepad.conf
sudo systemctl restart twin-gamepad
```

### Diagnostic tools

| Command | Purpose |
|---|---|
| `twin-gamepad list` | list receivers and interfaces |
| `twin-gamepad diagnose` | full report (descriptors, drivers, permissions) |
| `twin-gamepad capture -d 30 -o file.jsonl` | record raw reports in hexadecimal |
| `twin-gamepad analyze file.jsonl` | analyze a capture (bytes and bits that change) |
| `twin-gamepad monitor` | live decoded state |
| `scripts/usbmon-capture.sh` | raw USB traffic, below the HID layer |

Without installing, use `./scripts/twin-gamepad <command>` (with `sudo` for hardware access).

### Troubleshooting

| Symptom | Fix |
|---|---|
| Gamepads appear but produce no events | check that the log shows `hidraw... (if2): kept open and drained`; older versions did not read interface 2 |
| `disabled by hub (EMI?)` in `dmesg`, receiver keeps dropping | electrical or port issue: use another rear USB 2.0 port, away from USB 3 ports and Wi-Fi adapters, or an extension cable |
| Game sees 4 controllers | the `71-twin-gamepad-hide-kernel-nodes.rules` rule (installed by default) hides the kernel's silent nodes |
| `no permission to open /dev/hidrawN` | use `sudo` or install the udev rules (step 4) |
| `cannot open /dev/uinput` | `sudo modprobe uinput` |

### Security and privacy

* The service runs without root, without network access and without capabilities, inside a systemd sandbox (`DevicePolicy=closed`).
* The udev rules match only this receiver's VID:PID.
* No kernel module is disabled or blacklisted. Everything is reverted by `uninstall.sh`.
* The driver only **reads** from the device. Nothing is sent to the receiver except through the manual `twin-gamepad write` command.

---

## Documentação / Documentation

* [docs/protocol.md](docs/protocol.md) – descritor HID, layout dos relatórios, capturas reais, causa raiz / HID descriptor, report layout, real captures, root cause
* [docs/architecture.md](docs/architecture.md) – módulos, decisões técnicas, matriz de testes / modules, design decisions, test matrix

## Testes / Tests

```bash
sudo pacman -S python-pytest
python -m pytest -q          # unitários / unit tests
sudo python -m pytest -q     # + integração com uinput real / + real uinput integration
```

## Créditos / Credits

* Desenvolvido com assistência de IA / Developed with AI assistance: **Claude (Anthropic)**, assistente de IA / AI assistant
* Arquitetura inspirada em / Architecture inspired by [JoostvdB94/ShanWanTwin_2-4Ghz_Linux](https://github.com/JoostvdB94/ShanWanTwin_2-4Ghz_Linux) (outro dispositivo, `2563:0555`; nenhum código copiado / different device, no code copied)

## Licença / License

MIT – ver / see [LICENSE](LICENSE).
