# PrintView3D

**Anteprima rapida per modelli 3D da stampa.** Apre file STL e 3MF, mostra la mesh completa con rendering accelerato dalla GPU e permette di misurare distanze direttamente sul modello.

## Download

Scarica l'ultima versione per Windows dalla pagina [Releases](https://github.com/germypan/PrintView3D/releases/latest):

- `PrintView3D.exe`: versione portatile.
- `PrintView3D-Setup.exe`: installatore per il profilo utente, con collegamento nel menu Start.

## Funzioni

- Apertura di STL binari/ASCII e 3MF con trasformazioni e materiali di base.
- Rotazione fluida della mesh completa tramite OpenGL.
- Viste isometrica e frontale, adattamento e zoom con rotellina.
- Pannello con larghezza, profondita e altezza in millimetri.
- Misura di distanze tra punti visibili: seleziona due punti per la distanza, altri punti per i segmenti successivi e il totale.
- Controllo automatico delle release GitHub all'avvio e controllo manuale dal pulsante `Aggiornamenti`.

## Comandi

- Trascina con il tasto sinistro sul modello per ruotare.
- Usa la rotellina per lo zoom.
- `Dimensioni` mostra o nasconde le quote del modello.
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
python -m PyInstaller --noconfirm --onefile --windowed --name PrintView3D --hidden-import=meshview_gpu stl_3mf_preview.py
```

L'app controlla le release pubbliche del repository `germypan/PrintView3D`. Se trova una versione piu recente, il pulsante `Aggiornamenti` apre la pagina da cui scaricarla.

