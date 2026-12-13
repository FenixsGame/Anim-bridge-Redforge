# Anim-bridge-Redforge



## Come si usa
1. **Installa**: Blender → Modifica → Preferenze → Add-on → Installa da disco → `rdr_anim_bridge.py`, poi attivalo.
   Servono RedForge e RDR2 installati (la cartella del gioco viene trovata da sola).
2. **Scheletro**: barra laterale (N) → scheda **Anim to Redm** → **Uomo** o **Donna**.
3. **Anima** l'armatura in Blender, oppure fai il **retarget**:
   File → Importa → FBX/BVH → sezione *Retarget* → **Rileva ossa** → **Retarget**.
4. **Esporta**: imposta Dizionario (es. `mieanim@saluto`), Clip, Cartella json e Cartella stream → **Esporta animazione**.
   Se l'animazione è un loop, prima premi **Chiudi il loop**.
5. **In gioco**: metti il `.ycd` nella cartella `stream` della tua risorsa e riproducilo con
   `TaskPlayAnim(PlayerPedId(), 'mieanim@saluto', 'saluto', 8.0, -8.0, -1, 1, 0, false, false, false)`.

> Usa un dizionario diverso per ogni clip. Se aggiorni un'animazione, cambia nome al dizionario o riavvia il client: il gioco li tiene in cache.



## How to use
1. **Install**: Blender → Edit → Preferences → Add-ons → Install from Disk → `rdr_anim_bridge.py`, then enable it.
   You need RedForge and RDR2 installed (the game folder is found automatically).
2. **Skeleton**: sidebar (N) → **Anim to Redm** tab → **Uomo** (male) or **Donna** (female).
3. **Animate** the armature in Blender, or **retarget**:
   File → Import → FBX/BVH → *Retarget* section → **Rileva ossa** (detect bones) → **Retarget**.
4. **Export**: set Dictionary (e.g. `myanims@wave`), Clip, json folder and stream folder → **Esporta animazione** (export).
   For a looping animation, press **Chiudi il loop** (close loop) first.
5. **In game**: put the `.ycd` in your resource's `stream` folder and play it with
   `TaskPlayAnim(PlayerPedId(), 'myanims@wave', 'wave', 8.0, -8.0, -1, 1, 0, false, false, false)`.

> Use one dictionary per clip. When you update an animation, rename the dictionary or restart the client: the game caches them.
