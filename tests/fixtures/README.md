# Fixtures

* `descriptor_if0.hex` – descritor **real** das interfaces 0/1 do receptor `20bc:5500`
  (123 bytes, transcrito do `lsusb -v`).
* `captures/*.jsonl` – capturas **reais** feitas com `twin-gamepad capture -o ...`.
  Cada arquivo aqui vira automaticamente um teste em `test_real_captures.py`.
  Nenhuma captura real existia quando os testes foram escritos.

Os relatórios usados em `test_protocol.py`, `test_controller.py` e `test_service.py`
são **sintetizados** a partir do layout declarado pelo descritor (`make_report` em
`conftest.py`). O descritor de consumer control usado para a interface 2 também é sintético.
