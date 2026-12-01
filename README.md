# Apple NumLock (`t7.apple-fnlock`)

Plugin usługi Omarchy dla klawiatur Apple. Napisany od zera, bez zależności od
Omagic.

## Zachowanie

- **Domyślnie:** `hid_apple fnmode=1` (media klawisze pierwsze) i NumLock OFF.
- Wtyczka działa **wyłącznie na klawiaturach Apple** (nazwa urządzenia w
  `/sys/class/input/inputN/name` zawiera `Apple`). Klawiatura wewnętrzna
  laptopa i inne urządzenia nie są ruszane.
- NumLock jest sprawdzany co 5 s i pilnowany jako wyłączony. `hid_apple`
  sprawdza `LED_NUML` na **fizycznym** urządzeniu i dopiero wtedy zamienia
  `J/K/L/U/I/O` na `1/2/3/4/5/6` — stąd `uuuu...4456312` zamiast liter.
  Wtyczka zeruje tylko diody klawiatur Apple przez helpera. Sama dioda,
  nie stan XKB z `hyprctl devices`, decyduje o mapowaniu.

Przełączanie trybu media ↔ F-klawisze nie jest częścią wtyczki: klawisz Fn na
tych klawiaturach nie wysyła zdarzenia klawisza, więc nie da się wykryć jego
przytrzymania. Tryb zmienia się przez `fnmode` w
`/sys/module/hid_apple/parameters/fnmode`.

Ustawienia można zmienić w
`~/.local/state/omarchy/apple-fnlock/settings.json`:

```json
{"fnmode": 1, "numlock": false}
```

## Instalacja

```bash
cd ~/.config/omarchy/plugins/t7.apple-fnlock
omarchy plugin enable t7.apple-fnlock
sudo ./install.sh
```

`install.sh` instaluje:

- `/usr/lib/t7-apple-fnlock/helper` — root helper (`fnmode 1|2` oraz
  `numlock on|off`),
- politykę polkit `com.t7.apple-fnlock.use` — dostęp wyłącznie dla aktywnej
  sesji lokalnej, bez hasła przy każdym przełączeniu.

NumLock jest wyłączany przez zapis `0` do diod LED klawiatur Apple (węzeł
`input-leds` w jądrze), nie przez sztuczny klawisz uinput.

Dodatkowo `~/.config/hypr/input.lua` ładuje
`~/.config/hypr/keymap-no-numlock.xkb` przez `input:kb_file`. Hyprland przy
każdej zmianie NumLock wysyła stan diody **do wszystkich klawiatur**
(`InputManager::updateKeyboardsLeds`), a po Bluetooth wybudza to klawiaturę
Apple i opóźnia następny klawisz. Ta keymapa to zwykły układ `pl` bez aktywnej
diody `Num Lock`, więc Hyprland zawsze nadaje `numlock=0` i nie wysyła
żadnego raportu LED. Sam modyfikator NumLock (klawiatura numeryczna) działa
normalnie.

`numlock_by_default = false` sprawia, że po zalogowaniu NumLock jest
wyłączony. Ręcznie można go przełączyć klawiszem **F6** na klawiaturze Apple
(`hid_apple` mapuje `KEY_F6 → KEY_NUMLOCK` w `fnmode=1`), ale dioda i tak
pozostaje zgaszona — wtyczka jest tu tylko zabezpieczeniem.

Keymapa **regeneruje się sama**. Wtyczka sprawdza co 15 s efektywne
`kb_rules`, `kb_model`, `kb_layout`, `kb_variant`, `kb_options`
(`hyprctl -j getoption input:kb_*`), kompiluje układ `xkbcli compile-keymap`,
usuwa `modifiers= NumLock;`, sprawdza czy xkbcommon kompiluje wynik, zapisuje
atomowo i robi `hyprctl reload` **tylko gdy plik się zmienił**. Zmiana układu
w Omarchy wystarczy — nic nie trzeba uruchamiać.

Zabezpieczenia: pomija się, gdy `input:kb_file` nie wskazuje wygenerowanego
pliku (ręczna keymapa nie jest nadpisywana), gdy `kb_file` nie jest ustawione
i gdy nie da się odczytać układu z Hyprlanda (nie zgadujemy). Błąd nigdy nie
przerywa pilnowania NumLocka.

Ręczne wywołanie (`scripts/keymap.py`):

```bash
python3 ~/.config/omarchy/plugins/t7.apple-fnlock/scripts/keymap.py [--no-apply|--stdout|--check]
```

Równoważne polecenie shell (jako rezerwa, zakłada `kb_file` na tym pliku):

```bash
xkbcli compile-keymap --layout pl --options omarchy:shift_caps_compose \
  | sed '/indicator "Num Lock" {/,/};/ { /modifiers= NumLock;/d }' \
  > ~/.config/hypr/keymap-no-numlock.xkb
```

## Testy

```bash
python3 -m unittest discover -s tests -v
omarchy plugin validate ~/.config/omarchy/plugins/t7.apple-fnlock
omarchy plugin list | grep t7.apple-fnlock
python3 scripts/fnlock.py          # diagnostyka: wypisuje stan fnmode i diod
```

## Odinstalowanie

```bash
sudo ./uninstall.sh
omarchy plugin disable t7.apple-fnlock
```
