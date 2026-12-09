# PrintView3D

**Un modo rapido per dare un’occhiata ai modelli 3D da stampa.** PrintView3D apre file STL e 3MF, mostra la mesh completa con rendering accelerato dalla GPU e permette di misurare distanze direttamente sul modello.

L’ho creato per un’esigenza pratica: quando devo controllare tanti file STL, aprire uno slicer per ogni anteprima rallenta il lavoro. PrintView3D mi serve per consultarli al volo. Lo aggiorno spesso aggiungendo le funzioni che mi servono e correggendo i bug che riscontro. **Non ha scopo di lucro ed è gratis per sempre.** Se lo provi, ogni suggerimento è benvenuto.

## Anteprima

| Modello e mesh wireframe | Modello 3D |
|---|---|
| ![Vaso turchese e wireframe](assets/printview3d-vase-wireframe.png) | ![Vaso turchese](assets/printview3d-vase.png) |

## Download

Scarica l'ultima versione per Windows dalla pagina [Releases](https://github.com/germypan/PrintView3D/releases/latest):

- `PrintView3D-Setup.exe`: installatore per il profilo utente, con collegamento nel menu Start e app installata completa di librerie.

Per aggiungere PrintView3D a `Apri con` e mostrare le miniature 3D in Esplora file, installa la versione `PrintView3D-Setup.exe`. La versione portatile non modifica le associazioni di Windows.

## Code signing policy

La firma delle release Windows tramite SignPath è in preparazione. Le release
attualmente pubblicate contengono installer senza firma Authenticode.

Il manutentore [germypan](https://github.com/germypan) è responsabile dei commit,
della revisione dei contributi e dell'approvazione delle richieste di firma.

### Privacy

PrintView3D elabora i modelli 3D sul computer. All'avvio contatta GitHub per
controllare le release e include la versione dell'app nello User-Agent.
L'installer viene scaricato quando l'utente avvia l'aggiornamento. Il controllo
e il download non inviano modelli a GitHub.
Si applica l'[informativa sulla privacy di GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).

## Licenza

Il codice e gli asset di PrintView3D sono distribuiti con [licenza MIT](LICENSE).
Le dipendenze di terze parti mantengono le rispettive licenze.

## Funzioni

- Apertura di STL binari/ASCII e 3MF con trasformazioni e materiali di base.
- Anteprima delle mesh poligonali OBJ, PLY e FBX in formato ASCII. L'importazione FBX mostra la geometria statica nelle coordinate della mesh; materiali, animazioni e trasformazioni di scena non vengono importati.
- Associazione Windows per aprire STL e 3MF dal menu `Apri con`, dalla riga di comando o trascinandoli nella finestra.
- Icona PrintView3D e miniature in Esplora file con l'anteprima geometrica del modello STL/3MF.
- Rotazione fluida della mesh completa tramite OpenGL.
- Viste isometrica e frontale, adattamento e zoom con rotellina.
- Scheda **Dati di stampa** con larghezza, profondità, altezza, volume della mesh e stime di consumo. Usa l'unità dichiarata dai 3MF; per STL, OBJ, PLY e FBX assume millimetri.
- La stima FDM usa PLA da 1,75 mm (1,24 g/cm³), guscio da 0,8 mm e riempimento al 15%. La stima della resina è per il modello pieno. Entrambe escludono supporti e scarti. Volume e stime richiedono una mesh chiusa con orientamento coerente; parti sovrapposte possono alterare i valori.
- Misura di distanze tra punti visibili: seleziona due punti per la distanza, altri punti per i segmenti successivi e il totale.
- Modalità `Superfici` con pareti curve in un colore uniforme e piani orizzontali distinti per altezza; puoi tornare ai colori originali del modello.
- Controllo automatico delle release GitHub all'avvio. Nell'app installata, `Aggiornamenti` scarica e verifica il setup, poi lo apre dopo la chiusura dell'app per completare l'installazione.

## Comandi

- Apri il menu dei comandi con il pulsante blu accanto a PrintView3D o con `F10`. Le frecce e `Invio` selezionano una voce.
- Nel menu seleziona `Italiano` o `English`. La scelta viene ricordata e vale anche per il setup.

- Trascina con il tasto sinistro sul modello per ruotare.
- Usa la rotellina per lo zoom.
- `Dimensioni` mostra o nasconde le quote del modello.
- `Superfici` attiva o disattiva i colori per tipo di superficie; STL e 3MF si aprono con questa modalità attiva, mentre i colori/materiali originali restano disponibili disattivandola.
- Dall'installatore, PrintView3D si registra tra le app per STL e 3MF e aggiunge il generatore di miniature di Esplora file. Se le miniature non compaiono subito, aggiorna la cartella o riavvia Esplora file per svuotare la cache delle icone.
- `Misura` attiva la selezione dei punti; `Azzera` cancella la misura.
- Scorciatoie: `O` apri, `F` adatta, `1` isometrica, `2` frontale, `M` misura, `D` dimensioni, `A` azzera.

## Avvio dai sorgenti

Richiede Python 3.10+ su Windows 64 bit:

```powershell
python -m pip install -r requirements.txt
python stl_3mf_preview.py
```

Per generare l'eseguibile portatile:

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --onedir --windowed --name PrintView3D --hidden-import=meshview_gpu stl_3mf_preview.py
```

L'app controlla le release pubbliche del repository `germypan/PrintView3D`. Il pulsante di aggiornamento scarica e verifica l'hash SHA-256 dell'installatore; dopo la conferma, chiude l'app e apre il setup. Il setup aggiorna l'intera cartella dell'app, incluse le librerie Python, e consente di riavviare PrintView3D. Le versioni precedenti aprono la pagina Releases per l'aggiornamento manuale.

## Esplora file e riparazione mesh

- Il pannello `Esplora file` mostra i modelli STL, 3MF, OBJ, PLY e FBX. La ricerca (`Ctrl+F`) include le sottocartelle. Seleziona `Questo PC` per cercare in tutti i dischi accessibili.
- La rotellina scorre l'elenco dentro Esplora file e controlla lo zoom sopra il modello. Nel menu blu, `Informazioni su PrintView3D` mostra versione, autore e licenza.
- `Controlla` segnala triangoli degeneri o duplicati, bordi aperti o non-manifold e problemi di orientamento.
- `Ripara` rimuove facce degeneri e duplicate, uniforma l'orientamento e chiude solo piccoli fori planari convessi. Le aperture complesse restano intatte e vengono segnalate.
- `Salva` esporta una nuova copia STL senza sovrascrivere l'originale. Riparando un 3MF, il progetto viene appiattito e non conserva colori, materiali o gerarchia di parti.
- Scorciatoie: `C` controllo mesh, `R` ripara, `S` salva la copia riparata.
- Per limitare l'uso di memoria, il controllo automatico è limitato a mesh fino a 200.000 triangoli.

- Apertura dei progetti 3MF multi-modello con oggetti collegati tramite l'estensione Production.
- L'installatore assegna un'icona PrintView3D di riserva ai file STL e 3MF; in Esplora file le miniature mostrano il modello quando Windows le genera.
- Il generatore di miniature supporta modelli 3MF collegati e viene registrato sia per estensione sia per tipo di file, per maggiore compatibilità con Esplora file.
- Le miniature STL riconoscono i file binari anche se l'intestazione inizia con `solid`, ignorano i triangoli non validi e campionano le facce per restare leggere.

