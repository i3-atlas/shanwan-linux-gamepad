# Arquitetura

```
/sys/class/hidraw/*  ──device.py──►  nós do receptor 20bc:5500, agrupados por receptor
                                      │  (report_descriptor de cada interface)
                                      ▼
                      hid_descriptor.py ─► protocol.GamepadLayout   (layout vindo do descritor)
                                      │
/dev/hidrawN ──hid_reader.py──► bytes ─► GamepadLayout.decode() ─► GamepadState
                                                                   │
                                     mapping.py (perfil/TOML) ─► controller.Controller
                                                                   │  só diferenças
                                                                   ▼
                                       virtual_gamepad.py ─► uinput.py ─► /dev/uinput
                                                                   │
                                                                   ▼
                                                  /dev/input/eventN, jsN  (P1, P2)
```

## Módulos

| Módulo | Responsabilidade |
|---|---|
| `hid_descriptor.py` | Parser de descritores HID: itens main/global/local, push/pop, faixas de usage, usages de 32 bits |
| `protocol.py` | `GamepadLayout` (posições de bits derivadas do descritor), `decode()` com validação, `GamepadState` imutável |
| `device.py` | Descoberta via sysfs (`uevent`: `HID_ID`, `HID_PHYS` → número da interface), sem dependência de udev/pyudev |
| `hid_reader.py` | Leitura não bloqueante de hidraw (1 `read()` = 1 relatório) e detecção de desconexão (`ENODEV`/`EIO`/EOF) |
| `mapping.py` | Perfis `kernel` / `standard` e arquivos TOML (botões, eixos, inversão, deadzone, hat como eixos ou botões) |
| `controller.py` | Estado → eventos. Emite só mudanças (o receptor repete relatórios em repouso) e gera os eventos neutros ao desconectar |
| `uinput.py` | Cliente uinput em stdlib pura (`fcntl.ioctl` + `struct`): `UI_DEV_SETUP`, `UI_ABS_SETUP`, `UI_GET_SYSNAME` |
| `virtual_gamepad.py` | Gamepad virtual (`UInputGamepad`) e *sinks* de teste/dry-run |
| `service.py` | Daemon: varredura, atribuição de jogadores, laço `select()`, hotplug |
| `capture.py` | Captura JSONL e análise offline |
| `tools.py` | `monitor` (estado decodificado ao vivo) e o assistente `map` |
| `diagnostics.py` | Relatório de sistema |
| `main.py` | CLI `twin-gamepad` |

## Decisões técnicas

1. **Layout derivado do descritor, não fixado no código.** O requisito era "nenhuma suposição não
   comprovada sobre o protocolo". O descritor é a declaração formal do próprio dispositivo. Se a
   captura mostrar divergência, o `analyze` aponta exatamente onde.
2. **Um jogador por interface gamepad**, em ordem de interface. O jogador fica associado ao par
   (receptor, interface), e assim um replug mantém P1/P2.
3. **Dispositivos virtuais persistentes.** Quando o receptor sai, os controles virtuais recebem
   "tudo solto" e continuam existindo. Assim jogos abertos não perdem o controle e os números
   `jsN` não mudam. `--no-keep-virtual` desativa esse comportamento.
4. **Hotplug por varredura do sysfs** (padrão: a cada 2 s, custo desprezível), combinada com a
   regra udev `SYSTEMD_WANTS`, que sobe o serviço quando o receptor é conectado. Isso evita a
   dependência de pyudev/netlink.
5. **uinput sem python-evdev.** Isso elimina a compilação de extensão C e deixa a API do kernel
   explícita. Requer kernel ≥ 4.5 e arquitetura com codificação `_IOC` genérica (x86/ARM/RISC-V).
6. **Identidade dos virtuais:** por padrão, o mesmo VID:PID do receptor, nome `Twin Gamepad P1/P2`
   e `phys=twin-gamepad/playerN`. No perfil `kernel` os códigos são idênticos aos que o
   `hid-input` geraria, então mapeamentos SDL existentes para `20bc:5500` continuam valendo.
   `--virtual-id` permite trocar a identidade.
7. **Coexistência com `hid_betopff`:** o módulo não é descarregado nem desvinculado. O hidraw
   recebe os relatórios de qualquer forma. Os nós `event`/`js` do kernel (que ficam mudos) podem
   ser escondidos por uma regra udev opcional e reversível.
8. **Privilégios mínimos:** o serviço roda como o usuário de sistema `twin-gamepad`. O acesso vem
   de regras udev específicas de `20bc:5500` e do `/dev/uinput`. O sandbox do systemd usa
   `DevicePolicy=closed`, sem rede e sem capabilities.

## Matriz de testes

| Item | Como foi testado | Resultado |
|---|---|---|
| Parser do descritor real | unitário (`test_hid_descriptor.py`) | ok |
| Decodificação (botões, hat, eixos, null state, tamanho, Report ID) | unitário com relatórios **sintetizados a partir do descritor** | ok |
| Identificação do receptor/interfaces | sysfs falso (`test_device.py`) | ok |
| Separação dos controles, uso simultâneo, relatório inválido | serviço com leitores falsos (`test_service.py`) | ok |
| Desconexão / reconexão | serviço com sysfs falso + `DeviceGone` | ok |
| Criação real de uinput, capacidades vistas pelo kernel, `EVIOCGABS` | kernel Linux 6.18 (WSL2), root (`test_linux_integration.py`) | ok |
| Pipeline completo com `select()` real → uinput → leitura em `/dev/input/eventN` | idem, hidraw emulado por socket `SEQPACKET` | ok |
| `capture` com `select()` real e destaque de bytes alterados | idem | ok |
| Unit systemd / regras udev | `systemd-analyze verify`, `udevadm verify` (só faltou o grupo, que ainda não existia) | ok |
| Receptor físico `20bc:5500`: protocolo | capturas reais (Arch, kernel 7.3.6) | ok, 0 erros |
| Receptor físico: serviço systemd → uinput → `evtest` nos 2 controles ao mesmo tempo | hardware real, 2026-12-19 | ok |
| Receptor físico: reconexão depois de queda da porta USB (EMI) | hardware real | ok |
| Steam / SDL / jogos | não disponível | não testado |
| `install.sh` em Arch real | executado pelo usuário | ok |
| `uninstall.sh` | só verificação de sintaxe (`bash -n`) | não executado |
