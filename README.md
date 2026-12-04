# Apple Keyboard (`t7.apple-keyboard`)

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
`~/.local/state/omarchy/apple-keyboard/settings.json`:

```json
{"fnmode": 1, "numlock": false}
```

## Klawisze podglądu jak na macOS (tylko klawiatury Apple)

Klawiatury Apple mają na F3/F4 klawisze z ikonami znanymi z macOS. W `fnmode=1`
(ustawianym przez wtyczkę) `hid_apple` nie wysyła dla nich zwykłego `F3`/`F4`,
lecz osobne kody Apple; tylko te kody wyzwalają podgląd:

| Klawisz na klawiaturze Apple | Kod evdev | Akcja | Wywołanie |
|---|---|---|---|
| F3 (Mission Control, podgląd okien) | `KEY_SCALE` (120) | podgląd okien (Altscape) | `omarchy-shell io.github.qempexe.altscape open` |
| F4 (Launchpad, podgląd aplikacji) | `KEY_ALL_APPLICATIONS` (204) | siatka aplikacji (dock) | `omarchy-shell omarchy.dock apps` |

- **Tylko klawiatury Apple.** Zdarzenia są czytane *read-only* z `/dev/input`
  wyłącznie z urządzeń, których nazwa zawiera `Apple` i które potrafią wysłać
  dany kod; klawiatura wewnętrzna laptopa i inne klawiatury nie są słuchane
  ani ruszane. Klawisz `Fn` nie jest potrzebny.
- Reaguje tylko na **wciśnięcie** (nie na puszczenie ani powtórkę autorepeat).
- Zwykłe `F3`/`F4` (np. `Fn`+`F3`, `Fn`+`F4`, albo `fnmode=2`) **nie**
  wyzwalają podglądu — tylko kody Apple `KEY_SCALE` / `KEY_ALL_APPLICATIONS`.
- Podgląd okien wymaga włączonego pluginu `io.github.qempexe.altscape`
  (Altscape); siatka aplikacji wymaga `omarchy.dock`. Komendy wołane są
  best-effort (`omarchy-shell -q`).
- Wywołanie emituje linię JSON `{"type":"key",...}` na stdout daemonu.

## Instalacja

```bash
cd ~/.config/omarchy/plugins/t7.apple-keyboard
omarchy plugin enable t7.apple-keyboard
sudo ./install.sh
```

`install.sh` instaluje:

- `/usr/lib/t7-apple-keyboard/helper` — root helper (`fnmode 1|2` oraz
  `numlock on|off`),
- politykę polkit `com.t7.apple-keyboard.use` — dostęp wyłącznie dla aktywnej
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
python3 ~/.config/omarchy/plugins/t7.apple-keyboard/scripts/keymap.py [--no-apply|--stdout|--check]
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
omarchy plugin validate ~/.config/omarchy/plugins/t7.apple-keyboard
omarchy plugin list | grep t7.apple-keyboard
python3 scripts/fnlock.py          # diagnostyka: wypisuje stan fnmode i diod
```

## Odinstalowanie

```bash
sudo ./uninstall.sh
omarchy plugin disable t7.apple-keyboard
```
