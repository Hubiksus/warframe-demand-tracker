# Warframe Demand Tracker

Lokalny ranking ofert z [warframe.market](https://warframe.market). Interfejs po polsku, eksport XLSX, wybór przedmiotów i weryfikacja bieżącego popytu.

## Uruchomienie

Na Windows z Pythonem 3.10+ i poleceniem `py` rozpakuj cały projekt i uruchom **start_here.bat**. Przy pierwszym starcie skrypt tworzy środowisko i instaluje zależności. Otwórz [127.0.0.1:8000](http://127.0.0.1:8000), jeśli przeglądarka nie wystartuje automatycznie. Zamknięcie konsoli zatrzymuje aplikację.

Na innych systemach lub przy ręcznej instalacji uruchom w katalogu projektu w aktywnym środowisku Pythona

```sh
python -m pip install -r requirements.txt
python webapp.py
```

Na Windows `build_exe.bat` tworzy `dist/wf_tracker.exe`. Aplikacja uruchamia lokalny serwer i otwiera przeglądarkę. Opcja `--no-browser` wyłącza automatyczne otwieranie. Umieść EXE w katalogu z prawem zapisu.

## Rynek na żywo

Uruchom EXE, `start_here.bat` lub `python webapp.py`. Skan PC startuje automatycznie, działa również z zamkniętą kartą i po ostatnim przedmiocie zaczyna następny obieg. Pozostaw konsolę otwartą. Przeglądarkę możesz ponownie otworzyć pod adresem [127.0.0.1:8000](http://127.0.0.1:8000). Wszystkie karty korzystają z jednego skanera.

- Tabela TOP 50 pobiera ranking co 4 sekundy. Każdy przedmiot ma własną godzinę odczytu. Pełny obieg przy 4005 pozycjach to około 47 minut lub dłużej. Skan działa stale i korzysta z łącza, dopóki go nie wstrzymasz lub nie zamkniesz programu.
- Skaner odpytuje oferty i historię bez użycia 120-sekundowej pamięci. Przy pierwszym starcie najpierw sprawdza pozycje z WATCHLIST, następnie pozostałe przedmioty. W kolejnych obiegach zaczyna od najstarszych odczytów. Przy błędach zachowuje ostatni udany odczyt i ponawia próbę w następnym obiegu. Po trzech kolejnych błędach robi 30 sekund przerwy.
- Wynik jest częściowy do momentu zebrania odczytów dla całego katalogu. Zmiana składu próby wpływa na indeks. Odczyt bez ofert i historii liczy się do postępu, ale nie dodaje wiersza. Godziny starsze niż 60 minut mają wyróżnienie. Po 2 godzinach dane przestają wchodzić do rankingu.
- Po każdym przedmiocie program zapisuje zagregowane dane lokalnie w `cache/live.sqlite3`. Po restarcie odtwarza dotychczasowe wyniki i priorytetowo sprawdza brakujące pozycje. Numer obiegu dotyczy bieżącej sesji.
- **Wstrzymaj** zatrzymuje pobieranie po bieżącej pozycji. **Wznów** kontynuuje skan. **Pobierz Excel** zapisuje wszystkie dostępne warianty z chwili pobierania. Eksport jest niezależny od plików analizy ręcznej.

## Analiza ręczna

Na czas ręcznej analizy skaner automatyczny wstrzymuje pobieranie. Po zakończeniu wraca do pracy, o ile nie został wstrzymany przyciskiem. Tryb CLI pozostaje jednorazowy.

1. Wybierz **Dzienny przegląd TOP 5** i **Cały rynek**, następnie **Uruchom analizę**. Sprawdź datę nad tabelą. Liczby kupna i sprzedaży dotyczą próbki do pięciu ofert na stronę na przedmiot, przed rozdzieleniem wariantów. Zestawienie jest aktualizowane raz na dobę.
2. Pobierz Excel, jeśli chcesz zachować ten raport. **Sprawdź TOP 10 na bieżąco** pobiera aktualne oferty i historię dla maksymalnie dziesięciu różnych przedmiotów z podglądu. Porównaj ich wolumen, liczbę kupujących i ceny. Możesz też wybrać **Bieżące oferty PC** i własny zestaw, korzystając z wyszukiwarki.
3. **Przelicz zapisany skan** używa całego ostatniego zbioru. Możesz zmienić sortowanie i limit bez pobierania danych. Data obserwacji pozostaje bez zmian. Nowy skan zastępuje zapis. Pliki znajdują się w `output/` obok programu. Podgląd obejmuje do 50 wierszy. Limit 0 eksportuje wszystkie warianty.

## Źródła i ograniczenia

| Dane | Źródło i częstotliwość |
| --- | --- |
| Katalog | [Manifest warframe.market v2](https://docs.warframe.market/docs/api/manifests/) z pamięcią na godzinę. Tylko dokładne identyfikatory z katalogu. |
| Dzienny przegląd | [Yumeo/wfmarket-prices](https://git.yumeo.dev/Yumeo/wfmarket-prices) gromadzi odpowiedzi TOP 5. Data odpowiada początkowi zbierania danych. Przy pobieraniu tracker sprawdza identyfikatory i odrzuca zestawienia starsze niż 36 godzin. Pamięć na 15 minut. |
| Bieżące oferty | [Orders v2](https://docs.warframe.market/docs/api/orders/), platforma PC, tylko widoczne oferty online i w grze po obu stronach. Pamięć procesu na 120 s z możliwością pominięcia. Czas przy każdym wierszu w Excelu jest podany w UTC. |
| Historia | Opcjonalne, wycofywane API v1, pole `statistics_closed`. Wolumen z 48 godzin oznacza liczbę sztuk w zgłoszonych zamknięciach. Nie dowodzi wykonania wszystkich transakcji w grze. Średnia z okna 90 dni uwzględnia wyłącznie dni z wpisami. |
| Zdobywanie | Opcjonalne [WFCD warframe-items](https://github.com/WFCD/warframe-items) przez [WarframeStat](https://api.warframestat.us/items) oraz [dane reliktów](https://github.com/WFCD/warframe-drop-data). Pierwsze pobranie może potrwać. Pliki w `cache/` są używane przez 24 h. Plat/min zakłada czas misji i szansę zdobycia, bez gwarancji sprzedaży. Overframe pozostaje eksperymentalny i domyślnie wyłączony. |

[Limit publicznego API](https://docs.warframe.market/docs/api/overview/) wynosi 3 żądania na sekundę. Proces utrzymuje odstęp co najmniej 0,35 s pomiędzy zapytaniami do warframe.market. Pełny bieżący skan 4000 pozycji z historią wymaga około 8000 zapytań i może trwać ponad 46 minut. Korzystaj z jednego procesu naraz. Przerwanie skanu zachowuje wcześniejszy zapis.

## Co mierzy indeks

- **Bieżące oferty z historią** uwzględniają wolumen 48 h (70%) oraz liczbę widocznych ofert kupna online (30%). Wariant bez obserwacji 48 h ma puste pole indeksu. Jeżeli w całym skanie brakuje wolumenu, program przechodzi na indeks ofert i pokazuje jego składniki.
- **Przegląd dzienny oraz skan bez historii** uwzględniają liczbę ofert kupna (70%) i ich aktywność (30%). Aktywność sumuje wagi zleceń kupna. Każda waga zaczyna od 1 i maleje o połowę co dobę od aktualizacji. Deklarowana ilość sztuk jest widoczna osobno i nie podbija wyniku.
- Sygnały są normalizowane przed ograniczeniem wyników według `100 × ln(1 + x) / ln(1 + maksimum)`. Gdy maksimum wynosi 0, sygnał wynosi 0. Porównuj indeksy tylko w obrębie jednego skanu. Wartość 100 przy jednym przedmiocie może wynikać z braku innych punktów odniesienia.
- Ceny uwzględniają wielkość pakietu. „Śr. 5” obejmuje maksymalnie pięć najtańszych ofert sprzedaży w próbie. Warianty mają osobne wiersze. R oznacza rangę, C i A liczbę gwiazdek cyan i amber. Kreska lub pusta komórka oznacza brak obserwacji.
- Arkusz **Metoda** zawiera edytowalne wagi. Po ich zmianie posortuj ponownie. Zmiana wag w Excelu działa na wyeksportowanych wierszach. Aby zmienić cały ranking, edytuj `config.py` i ponownie uruchom wersję źródłową.

## CLI i testy

```sh
python main.py
python main.py --live --watchlist
python main.py --live --watchlist --no-history --sort buy_orders_count
python main.py --wfcd --sort estimated_grind_yield --limit 50
python -m unittest discover -s tests -v
python scripts/benchmark.py
```

Domyślny CLI pobiera dzienny przegląd. `WATCHLIST`, limit pełnego skanu, limit eksportu i wagi są w `config.py`. Testy jednostkowe działają offline. Benchmark wykonuje świeży skan 10 przedmiotów z historią i WFCD, zapisuje XLSX i sprawdza 15 powtórzeń bez nowych zapytań do rynku. Mierzy czas od rozpoczęcia skanu do zapisu arkusza, bez startu interpretera, odświeżania strony i zapisu JSON. Pierwsze pobranie WFCD i obciążenie sieci wpływają na pomiar.

Gdy źródło dzienne jest niedostępne, wybierz bieżące oferty. Przy błędzie zapisu zamknij plik wynikowy w Excelu. Stare raporty bez oznaczenia źródła i wersji danych nie są ładowane jako wynik nowego skanu.
