# Fenixs · RDR Anim Bridge, by Fenixs: ponte Blender <-> RedForge per le animazioni dei ped (e dei prop con scheletro).
# - Importa scheletro: da `rf skeleton male --json` (o female, player, <yft>) crea un'armatura
#   con ogni osso orientato esattamente come la posa di riposo di RDR.
# - Importa animazione: un .rfanim.json diventa un'azione (per modificare pose gia' fatte).
# - Esporta: campiona l'azione (IK e vincoli compresi) a ogni frame -> .rfanim.json -> `rf anim-bake` -> .ycd
# In Blender le ossa puntano al figlio (IK/vincoli funzionano); all'export la posa viene riportata agli assi RDR:
#   chiave RDR = (posa_padre_RDR * riposo_locale_RDR)^-1 * posa_osso_RDR   (locale = T(pos) * R(rot) * T(loc) * R(euler))
bl_info = {
    "name": "Fenixs · Anim to RF Bridge",
    "author": "Fenixs",
    "version": (0, 3, 0),
    "blender": (4, 2, 0),
    "location": "Vista 3D > barra laterale (N) > Anim to Redm",
    "description": "Scheletri RDR2 da rf skeleton, export animazioni in .rfanim.json / .ycd con rf anim-bake",
    "category": "Animation",
}

import bpy, json, os, subprocess, math
from mathutils import Matrix, Quaternion, Euler, Vector

ORDERS = {'xyz': 'XYZ', 'xzy': 'XZY', 'yxz': 'YXZ', 'yzx': 'YZX', 'zxy': 'ZXY', 'zyx': 'ZYX'}
BODY = ['SKEL_ROOT', 'SKEL_Pelvis', 'SKEL_Spine0', 'SKEL_Spine1', 'SKEL_Spine2', 'SKEL_Spine3', 'SKEL_Spine4',
        'SKEL_Spine5', 'SKEL_Neck0', 'SKEL_Head'] + ['SKEL_%s_%s' % (s, b) for s in 'LR' for b in
        ('Thigh', 'Calf', 'Foot', 'Clavicle', 'UpperArm', 'Forearm', 'Hand')]


# ------------------------------------------------------------------ logica (usabile anche da script)
def load_skeleton(path):
    j = json.load(open(path, encoding='utf-8-sig'))
    return j['bones'] if isinstance(j, dict) else j


def rest_world(B):
    W = []
    for b in B:
        q = b['rotation']
        m = Matrix.Translation(b['position']) @ Quaternion((q[3], q[0], q[1], q[2])).to_matrix().to_4x4()
        W.append(W[b['parent']] @ m if b['parent'] is not None else m)
    return W


def _rest_local(db):                    # riposo RDR dell'osso rispetto al padre: T(pos) * R(rot)
    q = db['rdr_rot']
    return Matrix.Translation(db['rdr_pos']) @ Quaternion((q[3], q[0], q[1], q[2])).to_matrix().to_4x4()


def _rdr_bones(obj):                    # ossa RDR in ordine padre -> figli, con riposo RDR nel mondo e correzione
    arm = obj.data; out, Wr = [], {}
    def walk(b):
        if 'rdr_tag' in b:
            rl = _rest_local(b)
            Wr[b.name] = (Wr[b.parent.name] @ rl) if b.parent and b.parent.name in Wr else rl
            # C: da orientamento Blender (osso che punta al figlio) a orientamento RDR
            out.append((b, rl, b.matrix_local.inverted() @ Wr[b.name]))
        for c in b.children: walk(c)
    for b in arm.bones:
        if not b.parent: walk(b)
    return out


def build_armature(context, path, name=None):
    """Crea l'armatura da uno scheletro json. Teste delle ossa nelle posizioni RDR, ossa che puntano al figlio
    (cosi' IK e vincoli di Blender funzionano); l'orientamento RDR e' ricostruito esatto all'export."""
    B = load_skeleton(path)
    W = rest_world(B)
    name = name or 'RDR_' + os.path.splitext(os.path.basename(path))[0]
    arm = bpy.data.armatures.new(name)
    obj = bpy.data.objects.new(name, arm)
    context.scene.collection.objects.link(obj)
    for o in context.view_layer.objects:
        if o: o.select_set(False)
    context.view_layer.objects.active = obj; obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    kids = {}
    for i, b in enumerate(B):
        if b['parent'] is not None: kids.setdefault(b['parent'], []).append(i)
    ebs, dirs, used, bn = [], {}, set(), []
    for i, b in enumerate(B):
        n = b['name'] if b['name'] not in used else '%s#%d' % (b['name'], b['tag'])   # nomi doppi nello scheletro
        used.add(n); bn.append(n)
        h = W[i].translation
        cand = [c for c in kids.get(i, []) if (W[c].translation - h).length > 0.01]
        main = [c for c in cand if B[c]['name'].startswith('SKEL_')] or cand
        if main:   # figlio principale: quello piu' lontano (es. Forearm -> Hand, non le ossa di torsione)
            c = max(main, key=lambda c: (W[c].translation - h).length)
            v = W[c].translation - h; L = v.length
        else:
            p = b['parent']; v = dirs.get(p) if p is not None else None
            if v is None or v.length < 1e-6: v = W[i].col[0].xyz
            L = 0.04
        d = v.normalized(); dirs[i] = d
        eb = arm.edit_bones.new(n)
        eb.head, eb.tail = h, h + d * max(L, 0.01)
        eb.align_roll(W[i].col[2].xyz)
        ebs.append(eb)
    for i, b in enumerate(B):
        if b['parent'] is not None: ebs[i].parent = ebs[b['parent']]; ebs[i].use_connect = False
    bpy.ops.object.mode_set(mode='OBJECT')
    for b, n in zip(B, bn):
        db = arm.bones[n]
        db['rdr_tag'] = int(b['tag']); db['rdr_name'] = b['name']
        db['rdr_rot'] = list(b['rotation']); db['rdr_pos'] = list(b['position'])
        obj.pose.bones[n].rotation_mode = 'XYZ'
    arm['rdr_skeleton'] = os.path.abspath(path)
    arm.display_type = 'STICK'
    sc = context.scene
    cur = sc.render.fps / sc.render.fps_base
    if abs(cur - 30) > 0.01: sc['rdrb_src_fps'] = cur     # fps dell'FBX appena importato: serve al retarget
    sc.render.fps, sc.render.fps_base = 30, 1.0
    return obj


def _interp(keys, fr):                   # valore di una curva al frame fr (lineare tra le chiavi)
    if fr <= keys[0]['frame']: return keys[0]['value']
    for a, b in zip(keys, keys[1:]):
        if a['frame'] <= fr <= b['frame']:
            if b['frame'] == a['frame'] or a.get('interpolation') == 'constant': return a['value']
            w = (fr - a['frame']) / (b['frame'] - a['frame']); return a['value'] + (b['value'] - a['value']) * w
    return keys[-1]['value']


def import_anim(context, obj, path, start=None):
    """Carica un .rfanim.json come chiavi sull'armatura (azione nuova) ai frame delle sue chiavi.
    Ritorna (dizionario, clip, frames)."""
    j = json.load(open(path, encoding='utf-8-sig'))
    sc = context.scene; f0 = sc.frame_start if start is None else start
    obj.animation_data_create(); obj.animation_data.action = bpy.data.actions.new(j.get('clip', 'clip'))
    J = {int(b['bone']): b for b in j['bones']}                    # per tag: i nomi possono ripetersi
    frames = sorted({k['frame'] for b in J.values() for ch in b['channels'] for k in ch['keys']}) or [0]
    bones = _rdr_bones(obj)
    for fr in frames:
        R, Bw = {}, {}
        for db, rl, Cc in bones:        # FK RDR -> posa Blender -> chiave locale Blender
            d = Matrix.Identity(4)
            jb = J.get(int(db['rdr_tag']))
            if jb:
                rot, loc, q = [0.0] * 3, [0.0] * 3, None
                for ch in jb['channels']:
                    v = _interp(ch['keys'], fr)
                    if ch['path'] == 'rotation_euler': rot[ch['index']] = v
                    elif ch['path'] == 'location': loc[ch['index']] = v
                    elif ch['path'] == 'rotation_quaternion': q = q or [1.0, 0, 0, 0]; q[ch['index']] = v
                rm = Quaternion(q).to_matrix() if q else Euler(rot, ORDERS.get(jb.get('rotation_mode', 'xyz'), 'XYZ')).to_matrix()
                d = Matrix.Translation(loc) @ rm.to_4x4()
            par = db.parent.name if db.parent and db.parent.name in R else None
            R[db.name] = (R[par] @ rl @ d) if par else rl @ d
            Bw[db.name] = R[db.name] @ Cc.inverted()
            if jb:
                rest_rel = (db.parent.matrix_local.inverted() @ db.matrix_local) if par else db.matrix_local
                basis = ((Bw[par] @ rest_rel) if par else rest_rel).inverted() @ Bw[db.name]
                pb = obj.pose.bones[db.name]; pb.rotation_mode = 'XYZ'
                pb.location = basis.translation
                pb.rotation_euler = basis.to_euler('XYZ', pb.rotation_euler)
                pb.keyframe_insert('location', frame=f0 + fr); pb.keyframe_insert('rotation_euler', frame=f0 + fr)
    sc.frame_start, sc.frame_end = f0, f0 + j['frames'] - 1
    return j.get('dictionary', ''), j.get('clip', ''), j['frames']


def _bone_selected(obj, name):
    pb = obj.pose.bones[name]
    if hasattr(pb, 'select'): return pb.select
    return obj.data.bones[name].select


def export_anim(context, obj, path, dictionary, clip, mode='MOVED', step=1, f0=None, f1=None):
    """Campiona la posa visibile (IK/vincoli compresi), la riporta agli assi RDR -> .rfanim.json.
    mode: MOVED | SELECTED | BODY | ALL."""
    sc = context.scene
    f0 = sc.frame_start if f0 is None else f0; f1 = sc.frame_end if f1 is None else f1
    bones = _rdr_bones(obj)
    frames = list(range(f0, f1 + 1, max(1, step)))
    if frames[-1] != f1: frames.append(f1)
    S = {db.name: [] for db, _, _ in bones}; prev = {}
    keep = sc.frame_current
    for f in frames:
        sc.frame_set(f)
        R = {}
        for db, rl, Cc in bones:
            m = obj.pose.bones[db.name].matrix
            R[db.name] = Matrix.Translation(m.translation) @ (m.to_3x3().normalized() @ Cc.to_3x3()).to_4x4()
            par = db.parent.name if db.parent and db.parent.name in R else None
            d = ((R[par] @ rl) if par else rl).inverted() @ R[db.name]
            e = d.to_euler('XYZ', prev[db.name]) if db.name in prev else d.to_euler('XYZ')
            prev[db.name] = e
            S[db.name].append((f - f0, tuple(e), tuple(d.translation)))
    sc.frame_set(keep)
    out = []
    for db, _, _ in bones:
        s = S[db.name]
        rot = any(abs(v) > 1e-4 for _, e, _ in s for v in e)
        loc = any(abs(v) > 1e-4 for _, _, t in s for v in t)
        if mode == 'MOVED': use = rot or loc
        elif mode == 'SELECTED': use = _bone_selected(obj, db.name)
        elif mode == 'BODY': use = db.name in BODY or rot or loc
        else: use = True
        if not use: continue
        chans = [{'path': 'rotation_euler', 'index': a,
                  'keys': [{'frame': fr, 'value': round(e[a], 5), 'interpolation': 'linear'} for fr, e, _ in s]}
                 for a in range(3)]
        if loc:
            chans += [{'path': 'location', 'index': a,
                       'keys': [{'frame': fr, 'value': round(t[a], 5), 'interpolation': 'linear'} for fr, _, t in s]}
                      for a in range(3)]
        out.append({'bone': int(db['rdr_tag']), 'name': db.get('rdr_name', db.name), 'rest_rotation': list(db['rdr_rot']),
                    'rest_position': list(db['rdr_pos']), 'rotation_mode': 'xyz', 'channels': chans})
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    json.dump({'dictionary': dictionary, 'clip': clip, 'frames': f1 - f0 + 1, 'bones': out},
              open(path, 'w', encoding='utf-8'), indent=1)
    return len(out)

# ------------------------------------------------------------------ loop
def loop_gap(context, obj):
    """Quanto il loop 'salta': per ogni osso l'angolo tra la posa (locale, vincoli compresi) del primo e dell'ultimo frame.
    Ritorna (gradi, nome osso) del peggiore."""
    sc = context.scene; cur = sc.frame_current
    def local():
        return {pb.name: ((pb.parent.matrix.inverted() @ pb.matrix) if pb.parent else pb.matrix).to_quaternion()
                for pb in obj.pose.bones}
    sc.frame_set(sc.frame_start); a = local()
    sc.frame_set(sc.frame_end); b = local()
    sc.frame_set(cur)
    def ang(q): x = q.angle; return min(x, 2 * math.pi - x)          # q e -q sono la stessa rotazione
    worst = max(((ang(a[n].rotation_difference(b[n])), n) for n in a), default=(0.0, ''))
    return math.degrees(worst[0]), obj.data.bones[worst[1]].get('rdr_name', worst[1]) if worst[1] else ''


def close_loop(context, obj, frames=10, keep_root_move=False):
    """Sfuma gli ultimi 'frames' frame di ogni curva verso il valore del primo frame, cosi' il loop non scatta.
    keep_root_move: non tocca la posizione dell'osso radice (avanzamento voluto)."""
    ad = obj.animation_data
    if not ad or not ad.action: raise RuntimeError("L'armatura non ha un'animazione")
    f0, f1 = context.scene.frame_start, context.scene.frame_end
    if f1 - f0 < 2: raise RuntimeError('Clip troppo corta')
    frames = max(1, min(frames, f1 - f0 - 1)); fa = f1 - frames
    root = next((b.name for b in obj.data.bones if not b.parent), '')
    fcs = ad.action.fcurves if hasattr(ad.action, 'fcurves') else [fc for l in ad.action.layers for s in l.strips
                                                                     for cb in s.channelbags for fc in cb.fcurves]
    n = 0
    for fc in fcs:
        # shortcut: con keep_root_move salta tutta la posizione della radice (anche l'altezza), se serve separare x/y da z va convertito nello spazio dell'osso
        if keep_root_move and fc.data_path == 'pose.bones["%s"].location' % root: continue
        d = fc.evaluate(f0) - fc.evaluate(f1)
        if 'rotation_euler' in fc.data_path: d = (d + math.pi) % (2 * math.pi) - math.pi   # niente giri di 360 gradi
        if abs(d) < 1e-6: continue
        for k in fc.keyframe_points:
            if k.co.x > fa:
                w = (k.co.x - fa) / frames
                k.co.y += d * w; k.handle_left.y += d * w; k.handle_right.y += d * w
        fc.update(); n += 1
    return n

def find_game_dir():
    """Cartella di RDR2: Rockstar Launcher, Steam (anche librerie su altri dischi) o Epic."""
    pf = os.environ.get('ProgramFiles', r'C:\Program Files'); pf86 = os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')
    c = [os.path.join(pf, 'Rockstar Games', 'Red Dead Redemption 2'), os.path.join(pf, 'Epic Games', 'RedDeadRedemption2')]
    steams = [os.path.join(pf86, 'Steam')] + ['%s:\\%s' % (d, s) for d in 'CDEFGH' for s in ('SteamLibrary', 'Steam', 'Program Files (x86)\\Steam')]
    vdf = os.path.join(pf86, 'Steam', 'steamapps', 'libraryfolders.vdf')
    if os.path.isfile(vdf):
        import re as _re
        steams += [p.replace('\\\\', '\\') for p in _re.findall(r'"path"\s+"([^"]+)"', open(vdf, encoding='utf-8', errors='ignore').read())]
    c += [os.path.join(s, 'steamapps', 'common', 'Red Dead Redemption 2') for s in steams]
    c += ['%s:\\%s' % (d, s) for d in 'DEFGH' for s in ('Rockstar Games\\Red Dead Redemption 2', 'Games\\Red Dead Redemption 2', 'Epic Games\\RedDeadRedemption2')]
    for p in c:
        if os.path.isfile(os.path.join(p, 'RDR2.exe')): return p
    return None


def _rf_env(rf=None, game=None):
    rf = rf or os.path.join(os.environ.get('ProgramFiles', r'C:\Program Files'), 'RedForge', 'rf.exe')
    if not os.path.isfile(rf):
        raise RuntimeError("RedForge non trovato (%s): installalo o indica rf.exe nelle Preferenze dell'add-on" % rf)
    env = dict(os.environ)
    game = game or env.get('REDFORGE_GAME_DIR') or find_game_dir()
    if not game or not os.path.isdir(game):
        raise RuntimeError("Cartella di RDR2 non trovata: indicala nelle Preferenze dell'add-on (Cartella RDR2)")
    env['REDFORGE_GAME_DIR'] = game
    return rf, env


def skeleton_json(model, rf=None, game=None, refresh=False):
    """`rf skeleton <male|female|player|file.yft> --json` -> json in cache. Ritorna il percorso."""
    cache = bpy.utils.user_resource('CONFIG', path='rdr_anim_bridge', create=True)
    out = os.path.join(cache, os.path.splitext(os.path.basename(model))[0] + '.json')
    if os.path.isfile(out) and not refresh and not model.lower().endswith('.yft'): return out
    rf, env = _rf_env(rf, game)
    r = subprocess.run([rf, 'skeleton', model, '--json'], capture_output=True, text=True, env=env)
    if r.returncode != 0 or '{' not in r.stdout:
        raise RuntimeError('rf skeleton %s: %s' % (model, (r.stderr or r.stdout)[-300:]))
    open(out, 'w', encoding='utf-8').write(r.stdout[r.stdout.index('{'):])
    return out


def bake(json_path, out_dir, rf=None, game=None):
    """rf anim-bake -> <out_dir>\\<dizionario>.ycd. Ritorna (ok, testo)."""
    rf, env = _rf_env(rf, game)
    os.makedirs(out_dir, exist_ok=True)
    r = subprocess.run([rf, 'anim-bake', json_path, '-o', out_dir], capture_output=True, text=True, env=env)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


# ------------------------------------------------------------------ corpo dummy (solo per vedere: l'export legge solo le ossa)
# (osso, fino a quale osso, raggio inizio, raggio fine, larghezza x / profondita' y)
DUMMY = [
    ('SKEL_Pelvis', 'SKEL_Spine1', 0.15, 0.14, 1.35), ('SKEL_Spine1', 'SKEL_Spine3', 0.14, 0.15, 1.3),
    ('SKEL_Spine3', 'SKEL_Spine5', 0.15, 0.16, 1.4), ('SKEL_Spine5', 'SKEL_Neck0', 0.16, 0.10, 1.5),
    ('SKEL_Neck0', 'SKEL_Head', 0.055, 0.05, 1.0),
] + [(a % s, b % s, r1, r2, w) for s in 'LR' for a, b, r1, r2, w in (
    ('SKEL_%s_Clavicle', 'SKEL_%s_UpperArm', 0.05, 0.055, 1.0), ('SKEL_%s_UpperArm', 'SKEL_%s_Forearm', 0.055, 0.045, 1.0),
    ('SKEL_%s_Forearm', 'SKEL_%s_Hand', 0.045, 0.033, 1.0), ('SKEL_%s_Thigh', 'SKEL_%s_Calf', 0.085, 0.06, 1.0),
    ('SKEL_%s_Calf', 'SKEL_%s_Foot', 0.058, 0.042, 1.0), ('SKEL_%s_Foot', 'SKEL_%s_Toe0', 0.045, 0.04, 1.3))]


def build_dummy(context, obj):
    """Mesh a capsule legata alle ossa principali (modificatore Armatura). Ricrea quella esistente."""
    import bmesh
    name = obj.name + '_dummy'
    old = bpy.data.objects.get(name)
    if old: bpy.data.objects.remove(old)
    TB = {b.get('rdr_name', b.name): b for b in obj.data.bones}
    bm = bmesh.new(); groups = []

    def seg(bone, p0, p1, r1, r2, w):
        d = p1 - p0
        if d.length < 1e-4: return
        rot = d.normalized().to_track_quat('Z', 'Y').to_matrix().to_4x4()
        m = Matrix.Translation((p0 + p1) / 2) @ rot @ Matrix.Diagonal((w, 1, 1, 1))
        res = bmesh.ops.create_cone(bm, cap_ends=True, segments=10, radius1=r1, radius2=r2, depth=d.length, matrix=m)
        groups.append((bone, list(res['verts'])))

    def ball(bone, c, r, sz=(1, 1, 1)):
        m = Matrix.Translation(c) @ Matrix.Diagonal((sz[0], sz[1], sz[2], 1))
        res = bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=r, matrix=m)
        groups.append((bone, list(res['verts'])))

    for a, b, r1, r2, w in DUMMY:
        if a in TB and b in TB: seg(TB[a].name, TB[a].head_local, TB[b].head_local, r1, r2, w)
    for a, r in (('SKEL_Pelvis', 0.15), ('SKEL_Spine5', 0.16)):
        if a in TB: ball(TB[a].name, TB[a].head_local, r, (1.35, 1.0, 0.8))
    for s in 'LR':
        for a in ('SKEL_%s_Thigh', 'SKEL_%s_Calf', 'SKEL_%s_UpperArm', 'SKEL_%s_Forearm'):
            if a % s in TB: ball(TB[a % s].name, TB[a % s].head_local, 0.06 if 'Arm' in a else 0.08)
        h = TB.get('SKEL_%s_Hand' % s); fa = TB.get('SKEL_%s_Forearm' % s)
        F = lambda d, k: TB.get('SKEL_%s_Finger%d%d' % (s, d, k))
        if h and F(2, 1):  # palmo + dita (3 falangi, l'ultima prolungata)
            seg(h.name, h.head_local, F(2, 1).head_local, 0.03, 0.028, 1.7)
            for d in range(5):
                ks = [F(d, k) for k in ((0, 1, 2) if d == 0 else (1, 2, 3))]
                if not all(ks): continue
                pts = [b.head_local for b in ks]
                pts.append(pts[-1] + (pts[-1] - pts[-2]) * 0.8)
                r = 0.011 if d == 0 else 0.009
                for b, p0, p1 in zip(ks, pts, pts[1:]): seg(b.name, p0, p1, r, r * 0.9, 1.0)
        elif h and fa:     # mano: prolunga l'avambraccio
            dv = (h.head_local - fa.head_local).normalized()
            seg(h.name, h.head_local, h.head_local + dv * 0.17, 0.035, 0.03, 1.6)
    hd = TB.get('SKEL_Head')
    if hd: ball(hd.name, hd.head_local + Vector((0, -0.02, 0.09)), 0.11, (0.85, 1.0, 1.1))
    bm.verts.index_update()                     # indici definitivi solo ora (la sfera riordina i vertici)
    groups = [(bone, [v.index for v in vs if v.is_valid]) for bone, vs in groups]
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    dm = bpy.data.objects.new(name, me); context.scene.collection.objects.link(dm)
    for bone, idx in groups:
        vg = dm.vertex_groups.get(bone) or dm.vertex_groups.new(name=bone)
        vg.add(idx, 1.0, 'REPLACE')
    for p in me.polygons: p.use_smooth = True
    dm.parent = obj; dm.matrix_parent_inverse = obj.matrix_world.inverted()
    mod = dm.modifiers.new('Armature', 'ARMATURE'); mod.object = obj
    dm.hide_select = True                       # non si seleziona per sbaglio al posto dell'armatura
    mat = bpy.data.materials.get('RDR_dummy') or bpy.data.materials.new('RDR_dummy')
    mat.diffuse_color = (0.72, 0.62, 0.52, 1.0); me.materials.append(mat)
    obj.show_in_front = True                    # ossa visibili sopra il corpo
    return dm

# ------------------------------------------------------------------ retarget (FBX/BVH umanoidi -> RDR)
import re
SIDE_SLOTS = [('shoulder', 'Clavicle', 'Clavicola'), ('upperarm', 'UpperArm', 'Braccio'), ('forearm', 'Forearm', 'Avambraccio'),
              ('hand', 'Hand', 'Mano'), ('thigh', 'Thigh', 'Coscia'), ('calf', 'Calf', 'Stinco'),
              ('foot', 'Foot', 'Piede'), ('toe', 'Toe0', 'Punta piede')]
# slot: (ossa RDR guidate, etichetta). Una sorgente puo' guidare piu' ossa RDR.
SLOTS = [('pelvis', ['SKEL_Pelvis', 'SKEL_Spine0'], 'Bacino'), ('spine_low', ['SKEL_Spine1'], 'Schiena bassa'),
         ('spine_mid', ['SKEL_Spine3'], 'Schiena media'), ('chest', ['SKEL_Spine6'], 'Petto'),
         ('neck', ['SKEL_Neck0'], 'Collo'), ('head', ['SKEL_Head'], 'Testa')] + \
        [('%s_%s' % (k, s), ['SKEL_%s_%s' % (s, r)], '%s %s' % (lab, 'sx' if s == 'L' else 'dx'))
         for s in 'LR' for k, r, lab in SIDE_SLOTS]
MAIN_SLOTS = len(SLOTS)
# dita: 3 ossa per dito. RDR: pollice Finger00-02 (dal metacarpo), altre FingerN1-N3 (FingerN0 = metacarpo, non guidato)
FINGERS = [('thumb', 'Pollice', 0), ('index', 'Indice', 1), ('middle', 'Medio', 2), ('ring', 'Anulare', 3), ('pinky', 'Mignolo', 4)]
FINGER_SLOTS = [('f_%s%d_%s' % (fn, k, s), ['SKEL_%s_Finger%d%d' % (s, d, k - 1 if d == 0 else k)],
                 '%s %d %s' % (lab, k, 'sx' if s == 'L' else 'dx'))
                for s in 'LR' for fn, lab, d in FINGERS for k in (1, 2, 3)]
SLOTS = SLOTS + FINGER_SLOTS
SLOT_TARGETS = {k: v for k, v, _ in SLOTS}
# catena schiena-testa di RDR: le vertebre senza sorgente vengono interpolate (curva morbida invece che a gradini)
# (il collo resta rigido come nella sorgente: spalmare la testa sul collo la sposterebbe di ~2 cm)
SPINE_CHAIN = ['SKEL_Spine0', 'SKEL_Spine1', 'SKEL_Spine2', 'SKEL_Spine3', 'SKEL_Spine4', 'SKEL_Spine5', 'SKEL_Spine6']
# ordine di risoluzione: il petto prima della schiena media (UE4 ha spine_01-03, UE5 spine_01-05)
RESOLVE = ['pelvis', 'chest', 'spine_mid', 'spine_low', 'neck', 'head'] + ['%s_%s' % (k, s) for s in 'LR' for k, _, _ in SIDE_SLOTS] + [k for k, _, _ in FINGER_SLOTS]

# preset: slot -> nomi candidati. {Side} = Left/Right, {S} = L/R, {s} = l/r
PRESETS = {
    'Mixamo': {'pelvis': ['Hips'], 'spine_low': ['Spine'], 'spine_mid': ['Spine1'], 'chest': ['Spine2'],
               'neck': ['Neck'], 'head': ['Head'], 'shoulder': ['{Side}Shoulder'], 'upperarm': ['{Side}Arm'],
               'forearm': ['{Side}ForeArm'], 'hand': ['{Side}Hand'], 'thigh': ['{Side}UpLeg'], 'calf': ['{Side}Leg'],
               'foot': ['{Side}Foot'], 'toe': ['{Side}ToeBase']},
    'CMU / BVH': {'pelvis': ['Hips'], 'spine_low': ['LowerBack'], 'spine_mid': ['Spine'], 'chest': ['Spine1'],
                  'neck': ['Neck', 'Neck1'], 'head': ['Head'], 'shoulder': ['{Side}Shoulder'], 'upperarm': ['{Side}Arm'],
                  'forearm': ['{Side}ForeArm'], 'hand': ['{Side}Hand'], 'thigh': ['{Side}UpLeg'], 'calf': ['{Side}Leg'],
                  'foot': ['{Side}Foot'], 'toe': ['{Side}ToeBase']},
    'Rokoko': {'pelvis': ['Hips'], 'spine_low': ['Spine'], 'spine_mid': ['Spine2'], 'chest': ['Spine4', 'Spine3'],
               'neck': ['Neck'], 'head': ['Head'], 'shoulder': ['{Side}Shoulder'], 'upperarm': ['{Side}Arm'],
               'forearm': ['{Side}ForeArm'], 'hand': ['{Side}Hand'], 'thigh': ['{Side}Thigh'], 'calf': ['{Side}Shin'],
               'foot': ['{Side}Foot'], 'toe': ['{Side}Toe']},
    'Unreal': {'pelvis': ['pelvis'], 'spine_low': ['spine_01'], 'spine_mid': ['spine_03', 'spine_02'], 'chest': ['spine_05', 'spine_03'],
               'neck': ['neck_01'], 'head': ['head'], 'shoulder': ['clavicle_{s}'], 'upperarm': ['upperarm_{s}'],
               'forearm': ['lowerarm_{s}'], 'hand': ['hand_{s}'], 'thigh': ['thigh_{s}'], 'calf': ['calf_{s}'],
               'foot': ['foot_{s}'], 'toe': ['ball_{s}']},
    'Rigify': {'pelvis': ['spine'], 'spine_low': ['spine.001'], 'spine_mid': ['spine.002'], 'chest': ['spine.003'],
               'neck': ['spine.004'], 'head': ['spine.006', 'head'], 'shoulder': ['shoulder.{S}'], 'upperarm': ['upper_arm.{S}'],
               'forearm': ['forearm.{S}'], 'hand': ['hand.{S}'], 'thigh': ['thigh.{S}'], 'calf': ['shin.{S}'],
               'foot': ['foot.{S}'], 'toe': ['toe.{S}']},
    'Character Creator / AccuRig': {'pelvis': ['CC_Base_Hip'], 'spine_low': ['CC_Base_Waist'], 'spine_mid': ['CC_Base_Spine01'],
               'chest': ['CC_Base_Spine02'], 'neck': ['CC_Base_NeckTwist01'], 'head': ['CC_Base_Head'],
               'shoulder': ['CC_Base_{S}_Clavicle'], 'upperarm': ['CC_Base_{S}_Upperarm'], 'forearm': ['CC_Base_{S}_Forearm'],
               'hand': ['CC_Base_{S}_Hand'], 'thigh': ['CC_Base_{S}_Thigh'], 'calf': ['CC_Base_{S}_Calf'],
               'foot': ['CC_Base_{S}_Foot'], 'toe': ['CC_Base_{S}_ToeBase']},
    'Daz Genesis': {'pelvis': ['hip'], 'spine_low': ['abdomenLower', 'abdomen'], 'spine_mid': ['abdomenUpper', 'abdomen2'],
               'chest': ['chestUpper', 'chest'], 'neck': ['neckLower', 'neck'], 'head': ['head'], 'shoulder': ['{s}Collar'],
               'upperarm': ['{s}ShldrBend', '{s}Shldr'], 'forearm': ['{s}ForearmBend', '{s}ForeArm'], 'hand': ['{s}Hand'],
               'thigh': ['{s}ThighBend', '{s}Thigh'], 'calf': ['{s}Shin'], 'foot': ['{s}Foot'], 'toe': ['{s}Toe']},
    'VRoid / VRM': {'pelvis': ['J_Bip_C_Hips'], 'spine_low': ['J_Bip_C_Spine'], 'spine_mid': ['J_Bip_C_Chest'],
               'chest': ['J_Bip_C_UpperChest', 'J_Bip_C_Chest'], 'neck': ['J_Bip_C_Neck'], 'head': ['J_Bip_C_Head'],
               'shoulder': ['J_Bip_{S}_Shoulder'], 'upperarm': ['J_Bip_{S}_UpperArm'], 'forearm': ['J_Bip_{S}_LowerArm'],
               'hand': ['J_Bip_{S}_Hand'], 'thigh': ['J_Bip_{S}_UpperLeg'], 'calf': ['J_Bip_{S}_LowerLeg'],
               'foot': ['J_Bip_{S}_Foot'], 'toe': ['J_Bip_{S}_ToeBase']},
}
# dita: {n} = 1..3, {nn} = 01..03
FINGER_NAMES = {
    'Mixamo': ('{Side}HandThumb{n}', '{Side}HandIndex{n}', '{Side}HandMiddle{n}', '{Side}HandRing{n}', '{Side}HandPinky{n}'),
    'Unreal': ('thumb_{nn}_{s}', 'index_{nn}_{s}', 'middle_{nn}_{s}', 'ring_{nn}_{s}', 'pinky_{nn}_{s}'),
    'Rigify': ('thumb.{nn}.{S}', 'f_index.{nn}.{S}', 'f_middle.{nn}.{S}', 'f_ring.{nn}.{S}', 'f_pinky.{nn}.{S}'),
    'Character Creator / AccuRig': ('CC_Base_{S}_Thumb{n}', 'CC_Base_{S}_Index{n}', 'CC_Base_{S}_Mid{n}', 'CC_Base_{S}_Ring{n}', 'CC_Base_{S}_Pinky{n}'),
    'Daz Genesis': ('{s}Thumb{n}', '{s}Index{n}', '{s}Mid{n}', '{s}Ring{n}', '{s}Pinky{n}'),
    'VRoid / VRM': ('J_Bip_{S}_Thumb{n}', 'J_Bip_{S}_Index{n}', 'J_Bip_{S}_Middle{n}', 'J_Bip_{S}_Ring{n}', 'J_Bip_{S}_Little{n}'),
}
for _p, _names in FINGER_NAMES.items():
    for (_fn, _, _), _tpl in zip(FINGERS, _names): PRESETS[_p]['f_' + _fn] = [_tpl]


def norm(n):
    """Nome confrontabile: senza namespace (mixamorig:), prefissi Rigify (DEF-/ORG-), minuscolo."""
    n = n.split(':')[-1]
    n = re.sub(r'^(mixamorig\d*[_:]|def-|org-)', '', n, flags=re.I)
    return n.lower()


def _cands(preset, slot):
    if slot in preset: return preset[slot]
    k, s = slot.rsplit('_', 1)
    side = {'Side': 'Left' if s == 'L' else 'Right', 'S': s, 's': s.lower()}
    if k.startswith('f_'): side.update(n=k[-1], nn='%02d' % int(k[-1])); k = k[:-1]
    return [c.format(**side) for c in preset.get(k, [])]


def user_presets():
    d = os.path.join(bpy.utils.user_resource('CONFIG', path='rdr_anim_bridge', create=True), 'presets')
    out = {}
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if fn.endswith('.json'):
                try: out[fn[:-5] + ' (mio)'] = {k: [v] for k, v in json.load(open(os.path.join(d, fn), encoding='utf-8')).items()}
                except Exception: pass
    return out


def save_preset(name, mapping):
    d = os.path.join(bpy.utils.user_resource('CONFIG', path='rdr_anim_bridge', create=True), 'presets')
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, re.sub(r'[^\w\- ]', '_', name) + '.json')
    json.dump({k: v for k, v in mapping.items() if v}, open(p, 'w', encoding='utf-8'), indent=1)
    return p


def _apply_preset(preset, bones):
    N = {}
    for b in bones: N.setdefault(norm(b), b)
    used, m = set(), {}
    for slot in RESOLVE:
        for c in _cands(preset, slot):
            b = N.get(norm(c))
            if b and b not in used: m[slot] = b; used.add(b); break
    return m


def _side(name):
    o = name.split(':')[-1]; o = re.sub(r'^(mixamorig\d*[_:]|def-|org-)', '', o, flags=re.I); low = o.lower()
    if re.search(r'(^|[_.\-\s])(l|left)([_.\-\s]|$)', low) or low.startswith('left') or re.match(r'^l[A-Z]', o) or 'left' in low: return 'L'
    if re.search(r'(^|[_.\-\s])(r|right)([_.\-\s]|$)', low) or low.startswith('right') or re.match(r'^r[A-Z]', o) or 'right' in low: return 'R'
    return None


FUZZY = {'shoulder': (['clavicle', 'shoulder', 'collar'], []),
         'upperarm': (['upperarm', 'upper_arm', 'uparm', 'shldr', 'arm'], ['fore', 'lower', 'hand']),
         'forearm': (['forearm', 'lowerarm', 'lower_arm', 'elbow'], ['hand']),
         'hand': (['hand', 'wrist'], ['thumb', 'index', 'middle', 'ring', 'pinky', 'finger']),
         'thigh': (['thigh', 'upleg', 'upperleg', 'upper_leg'], []),
         'calf': (['calf', 'shin', 'lowerleg', 'lower_leg', 'knee', 'leg'], ['up', 'upper', 'thigh']),
         'foot': (['foot', 'ankle'], ['toe']), 'toe': (['toe', 'ball'], ['end', 'nub', 'tip'])}
SKIP = ['twist', 'roll', 'helper', 'ik', 'pole', 'nub', 'end', 'target', 'ctrl', 'mch']


def _fuzzy(arm, m):
    """Completa gli slot mancanti con nomi 'a parole chiave' (rig sconosciuti)."""
    bones = [b.name for b in arm.bones]
    used = set(m.values())
    def pick(words, bad, side):
        best = None
        for b in bones:
            n = norm(b)
            if b in used or any(s in n for s in SKIP) or any(x in n for x in bad): continue
            if side and _side(b) != side: continue
            if not side and _side(b): continue
            for i, w in enumerate(words):
                if w in n:
                    key = (i, len(n))
                    if best is None or key < best[0]: best = (key, b)
                    break
        return best[1] if best else None
    for slot, words in (('pelvis', ['hips', 'hip', 'pelvis']), ('head', ['head']), ('neck', ['neck'])):
        if slot not in m:
            b = pick(words, [], None)
            if b: m[slot] = b; used.add(b)
    for s in 'LR':
        for k, (words, bad) in FUZZY.items():
            slot = '%s_%s' % (k, s)
            if slot not in m:
                b = pick(words, bad, s)
                if b: m[slot] = b; used.add(b)
    # schiena: catena dal collo in giu' fino al bacino
    if 'neck' in m and 'pelvis' in m:
        chain, b = [], arm.bones[m['neck']].parent
        while b and b.name != m['pelvis']:
            chain.insert(0, b.name); b = b.parent
        if b and chain:
            for slot, i in (('spine_low', 0), ('chest', len(chain) - 1), ('spine_mid', len(chain) // 2)):
                if slot not in m and chain[i] not in used: m[slot] = chain[i]; used.add(chain[i])
    return m


def _by_names(src):
    """Riconoscimento dai nomi: preset migliore + parole chiave per i buchi."""
    names = [b.name for b in src.data.bones]
    best = ('', {})
    for pname, p in list(user_presets().items()) + list(PRESETS.items()):
        m = _apply_preset(p, names)
        if len(m) > len(best[1]): best = (pname, m)
    pname, m = best
    if len(m) < 8: pname, m = '', {}
    return pname, _fuzzy(src.data, m)


def _struct(src):
    """Riconosce le ossa dalla FORMA dello scheletro, senza leggere i nomi.
    bacino = osso da cui scendono due catene fino a terra; schiena = catena che sale; petto = osso da cui partono
    le braccia; sinistra/destra dalla posizione (avanti = direzione dei piedi). Le ossa intermedie (twist) si
    scartano con le proporzioni umane. Ritorna ({slot: osso}, [avvisi])."""
    Mw = src.matrix_world; B = src.data.bones
    H = {b.name: Mw @ b.head_local for b in B}; T = {b.name: Mw @ b.tail_local for b in B}
    # altezza dalle teste delle ossa: le code delle ossa finali (es. HeadTop_End) all'import hanno lunghezze a caso
    floor = min(p.z for p in H.values()); top = max(p.z for p in H.values()); Ht = top - floor
    if Ht < 1e-6: return {}, ['scheletro vuoto'], set()
    sub, dep = {}, {}
    def walk(b):
        s, d = [b.name], 0
        for c in b.children:
            s += walk(c); d = max(d, dep[c.name])
        sub[b.name] = s; dep[b.name] = d + 1; return s
    for b in B:
        if not b.parent: walk(b)
    zmin = {n: min(min(H[x].z, T[x].z) for x in s) for n, s in sub.items()}
    zmax = {n: max(max(H[x].z, T[x].z) for x in s) for n, s in sub.items()}
    def follow(n, key):                                     # catena principale: a ogni passo il figlio "migliore"
        ch = [n]
        while B[ch[-1]].children: ch.append(max((c.name for c in B[ch[-1]].children), key=key))
        return ch
    m, warn, bad = {}, [], set()
    # --- bacino e gambe
    def legs_of(n): return [c.name for c in B[n].children if zmin[c.name] < floor + 0.15 * Ht and zmin[c.name] < H[n].z - 0.25 * Ht]
    hubs = [b.name for b in B if len(legs_of(b.name)) >= 2]
    if not hubs: return {}, ['gambe non trovate'], set()
    hub = max(hubs, key=lambda n: len(B[n].parent_recursive))
    m['pelvis'] = hub
    legs = sorted(legs_of(hub), key=lambda n: zmin[n])[:2]
    legch = []
    for lg in legs:
        ch = follow(lg, lambda n: -zmin[n])
        kz = floor + 0.5 * (H[hub].z - floor)
        knee = min(ch[1:], key=lambda n: abs(H[n].z - kz)) if len(ch) > 1 else None
        if not knee: warn.append('gamba incompleta'); continue
        ki = ch.index(knee)
        up = [n for n in ch[:ki] if H[n].z >= H[knee].z + 0.6 * (H[hub].z - H[knee].z)]
        thigh = up[-1] if up else ch[max(0, ki - 1)]
        dn = [n for n in ch[ki + 1:] if H[n].z < H[knee].z - 0.6 * (H[knee].z - floor)]
        foot = dn[0] if dn else None
        toe = None
        if foot:
            fi = ch.index(foot)
            for n in ch[fi + 1:]:
                d = H[n] - H[foot]; d.z = 0
                if d.length > 0.02 * Ht: toe = n; break
            tip = H[toe] if toe else T[foot]
            if toe and B[toe].children: tip = H[ch[-1]]
        legch.append((thigh, knee, foot, toe, (tip - H[foot]) if foot else Vector()))
    fwd = Vector()
    for *_, v in legch: v = v.copy(); v.z = 0; fwd += v.normalized() if v.length > 1e-6 else Vector()
    if fwd.length < 1e-6: fwd = Vector((0, -1, 0)); warn.append('direzione dei piedi non chiara')
    fwd.normalize(); left = Vector((0, 0, 1)).cross(fwd)
    for thigh, knee, foot, toe, _ in legch:
        s = 'L' if (H[thigh] - H[hub]).dot(left) > 0 else 'R'
        for k, n in (('thigh', thigh), ('calf', knee), ('foot', foot), ('toe', toe)):
            if n: m['%s_%s' % (k, s)] = n
    if not ('thigh_L' in m and 'thigh_R' in m): warn.append('le due gambe risultano dallo stesso lato')
    # --- schiena: dal bacino (o un suo antenato) il ramo che sale
    sp, a = None, B[hub]
    while a and not sp:
        ups = [c.name for c in a.children if hub not in sub[c.name] and zmax[c.name] > H[a.name].z + 0.25 * Ht]
        if ups: sp = max(ups, key=lambda n: zmax[n])
        a = a.parent
    if not sp: warn.append('schiena non trovata'); return m, warn, bad
    ch = follow(sp, lambda n: zmax[n])
    def lat(p, q): d = p - q; d.z = 0; return d.length
    arms, ci = [], None
    for i, n in enumerate(ch):
        for c in B[n].children:
            if c.name in ch: continue
            reach = max(lat(H[x], H[n]) for x in sub[c.name])
            if reach > 0.2 * Ht: arms.append((reach, i, c.name))
    arms = sorted(arms, reverse=True)[:2]
    if len(arms) == 2:
        ci = max(arms[0][1], arms[1][1]); m['chest'] = ch[ci]
    else: warn.append('braccia non trovate')
    if ci is not None:
        sp_b = ch[:ci]
        if sp_b: m['spine_low'] = sp_b[0]
        if len(sp_b) >= 2: m['spine_mid'] = sp_b[len(sp_b) // 2]
        rest = ch[ci + 1:]
        if len(rest) >= 3 and not B[rest[-1]].children: rest = rest[:-1]       # osso finale in cima alla testa (se c'e' anche il collo)
        if rest:
            z0 = H[rest[0]].z
            hd = [n for n in rest if H[n].z <= z0 + 0.10 * Ht]                 # niente ossa del viso
            m['head'] = hd[-1]
            if len(hd) >= 2: m['neck'] = hd[0]
    # --- braccia
    for _, i, root in arms:
        r0 = H[root]
        ach = follow(root, lambda n: max((H[x] - r0).length for x in sub[n]))
        hand = next((n for n in ach[1:] if sum(1 for c in B[n].children if dep[c.name] >= 2) >= 3), None)
        if not hand:
            tipp = max([H[n] for n in ach] + [T[n] for n in ach], key=lambda p: (p - r0).length)
            hand = min(ach[2:] or ach, key=lambda n: abs((tipp - H[n]).length - 0.10 * Ht))
        hi = ach.index(hand)
        if hi < 2: warn.append('braccio troppo corto'); continue
        fore = min(ach[:hi], key=lambda n: abs((H[hand] - H[n]).length - 0.146 * Ht))
        fi = ach.index(fore)
        lf = (H[hand] - H[fore]).length                                       # braccio ~ 1.1 x avambraccio
        upper = min(ach[:fi] or [fore], key=lambda n: abs((H[fore] - H[n]).length - 1.1 * lf))
        ui = ach.index(upper)
        s = 'L' if (H[hand] - H[ch[i]]).dot(left) > 0 else 'R'
        if ui > 0: m['shoulder_' + s] = ach[ui - 1]
        m['upperarm_' + s], m['forearm_' + s], m['hand_' + s] = upper, fore, hand
        # dita: catene che partono dalla mano. Pollice = quella che si allarga di piu' dall'asse della mano,
        # le altre in ordine dal lato del pollice (indice) al lato opposto (mignolo)
        hh = H[hand]
        fch = [follow(c.name, lambda n: dep[n]) for c in B[hand].children if dep[c.name] >= 2]
        if len(fch) >= 2:
            axis = sum((H[fc[-1]] - hh for fc in fch), Vector()).normalized()
            th = max(fch, key=lambda fc: (H[fc[-1]] - hh).angle(axis, 0.0))
            tv = H[th[-1]] - hh; perp = tv - axis * tv.dot(axis)
            others = [fc for fc in fch if fc is not th]
            if perp.length > 1e-6: others.sort(key=lambda fc: -sum(((H[n] - hh).dot(perp) for n in fc), 0.0) / len(fc))
            def phal(fc, thumb):
                if thumb: return fc[:3]
                if len(fc) >= 2 and (H[fc[0]] - hh).length < 0.5 * (H[fc[1]] - hh).length: return fc[1:4]   # c'e' il metacarpo
                return fc[:3]
            for (fn, _, _), fc in zip(FINGERS, [th] + others[:4]):
                for k, n in enumerate(phal(fc, fn == 'thumb')): m['f_%s%d_%s' % (fn, k + 1, s)] = n
    if not ('hand_L' in m and 'hand_R' in m): warn.append('le due braccia risultano dallo stesso lato')
    # --- controlli di proporzione
    def ln(a_, b_): return (H[m[b_]] - H[m[a_]]).length if a_ in m and b_ in m else None
    for s in 'LR':
        for a_, b_, c_, lab in (('thigh', 'calf', 'foot', 'gamba'), ('upperarm', 'forearm', 'hand', 'braccio')):
            l1, l2 = ln('%s_%s' % (a_, s), '%s_%s' % (b_, s)), ln('%s_%s' % (b_, s), '%s_%s' % (c_, s))
            if l1 and l2 and not 0.55 < l1 / l2 < 1.8:
                warn.append('proporzioni strane: %s %s' % (lab, 'sx' if s == 'L' else 'dx'))
                bad.update('%s_%s' % (k, s) for k in (a_, b_, c_))
    return m, warn, bad


def detect(src):
    """Riconosce lo scheletro unendo FORMA e NOMI. Ritorna (etichetta, {slot: osso}, {slot: 'ok'|'warn'}, [avvisi]).
    Nomi di un preset noto o tuo: si usano quelli e la forma li controlla. Rig sconosciuto: vince la forma.
    'warn' = forma e nomi non concordano, o trovato solo dalle parole chiave."""
    pname, mn = _by_names(src)
    try: ms, warn, bad = _struct(src)
    except Exception as e: ms, warn, bad = {}, ['forma: ' + str(e)], set()
    trust = bool(pname)                       # nomi di un preset noto (o tuo): affidabili, la forma li controlla
    m, conf = {}, {}
    for slot, _, _ in SLOTS:
        a, b = ms.get(slot), mn.get(slot)
        if trust and b: m[slot], conf[slot] = b, ('ok' if a in (None, b) else 'warn')
        elif a: m[slot], conf[slot] = a, ('ok' if (b in (None, a)) else 'warn')
        elif b: m[slot], conf[slot] = b, 'warn'
    for slot in bad:
        if slot in conf: conf[slot] = 'warn'
    src_lab = pname or 'rig sconosciuto'
    lab = '%s · forma %s' % (src_lab, 'OK' if ms and not warn else ('con avvisi' if ms else 'non letta'))
    return lab, m, conf, warn

def find_source(context, tgt):
    st = getattr(context.scene, 'rdrb', None)
    if st and st.source and st.source.type == 'ARMATURE': return st.source
    arms = [o for o in context.scene.objects if o.type == 'ARMATURE' and o is not tgt and 'rdr_skeleton' not in o.data]
    return arms[0] if len(arms) == 1 else None


def _facing(left):                       # avanti = sinistra x su (RDR: sinistra +X -> avanti -Y)
    f = left.cross(Vector((0, 0, 1))); f.z = 0
    return f.normalized() if f.length > 1e-6 else Vector((0, -1, 0))


HAND_POSES = {'RELAXED': ((5, 10, 10), (15, 20, 12)), 'FIST': ((20, 35, 35), (80, 95, 65)), 'OPEN': ((0, 0, 0), (0, 0, 0))}


def retarget(context, src, tgt, mapping=None, in_place=True, fps=30, src_fps=None, hand_pose='RELAXED'):
    """Trasferisce l'azione di 'src' (scheletro umanoide) sull'armatura RDR 'tgt' (chiavi nuove, 30 fps).
    mapping: {slot: osso sorgente}; None = riconoscimento automatico.
    1) gira la sorgente perche' guardi come RDR (-Y); 2) mette RDR nella posa di riposo della sorgente
    (ogni osso punta come quello sorgente: T-pose vs A-pose); 3) a ogni frame applica la rotazione della sorgente
    rispetto al suo riposo, nel mondo. Ritorna (frame creati, ossa mappate)."""
    sc = context.scene
    if mapping is None: mapping = detect(src)[1]
    TB = {b.get('rdr_name', b.name): b.name for b in tgt.data.bones}
    pairs = [(sb, TB[r]) for slot, sb in mapping.items() if sb in src.data.bones
             for r in SLOT_TARGETS.get(slot, []) if r in TB]
    if len(pairs) < 10: raise RuntimeError('Troppe poche ossa abbinate (%d): controlla gli abbinamenti' % len(pairs))
    for need in ('pelvis', 'thigh_L', 'thigh_R', 'foot_L', 'foot_R'):
        if need not in mapping: raise RuntimeError('Manca l\'abbinamento: ' + dict((k, l) for k, _, l in SLOTS)[need])
    drive = {r: s for s, r in pairs}                          # osso RDR -> osso sorgente
    # schiena e collo: le vertebre RDR senza sorgente prendono una rotazione intermedia tra le due guidate vicine
    chain = [TB[n] for n in SPINE_CHAIN if n in TB]
    anchors = [i for i, n in enumerate(chain) if n in drive]
    hz = [tgt.data.bones[n].head_local for n in chain]
    cum = [0.0]
    for i in range(1, len(hz)): cum.append(cum[-1] + (hz[i] - hz[i - 1]).length)
    blend = {}                                                # osso RDR -> (osso guidato sotto, sopra, peso)
    for lo, hi in zip(anchors, anchors[1:]):
        for i in range(lo + 1, hi):
            blend[chain[i]] = (chain[lo], chain[hi], (cum[i] - cum[lo]) / max(cum[hi] - cum[lo], 1e-6))
    # direzione: la sorgente viene girata attorno a Z per guardare come l'armatura RDR
    Mw0 = src.matrix_world
    sl = (Mw0 @ src.data.bones[mapping['thigh_L']].head_local) - (Mw0 @ src.data.bones[mapping['thigh_R']].head_local)
    tl = tgt.data.bones[TB['SKEL_L_Thigh']].head_local - tgt.data.bones[TB['SKEL_R_Thigh']].head_local
    fs, ft = _facing(sl), _facing(tl)
    yaw = math.atan2(fs.cross(ft).z, fs.dot(ft))
    Mw = Matrix.Rotation(yaw, 4, 'Z') @ Mw0
    s_rest = {b.name: (Mw @ b.matrix_local) for b in src.data.bones}
    SB = {'Hips': mapping['pelvis'], 'LeftFoot': mapping['foot_L'], 'RightFoot': mapping['foot_R']}
    def nrm(m): return m.to_3x3().normalized()
    # --- ossa RDR in ordine, riposo (Blender) e relazione col padre
    order = []
    def walk(b):
        order.append(b)
        for c in b.children: walk(c)
    for b in tgt.data.bones:
        if not b.parent: walk(b)
    t_rest = {b.name: b.matrix_local for b in tgt.data.bones}
    # --- dita senza sorgente: posa fissa, piegate verso il palmo
    fixed = {}
    if hand_pose in HAND_POSES:
        ang = HAND_POSES[hand_pose]
        for s in 'LR':
            def nm(x): return TB.get('SKEL_%s_%s' % (s, x))
            def hp(x): return tgt.data.bones[nm(x)].head_local
            if not all(nm(x) for x in ('Finger11', 'Finger41', 'Finger21', 'Finger22')): continue
            along = (hp('Finger22') - hp('Finger21')).normalized()
            n = along.cross((hp('Finger11') - hp('Finger41')).normalized()).normalized()
            bend = Vector()                                       # verso del palmo: dove le dita sono gia' piegate a riposo
            for d in '1234':
                if not nm('Finger%s3' % d): continue
                u = (hp('Finger%s2' % d) - hp('Finger%s1' % d)).normalized(); w = hp('Finger%s3' % d) - hp('Finger%s2' % d)
                bend += w - u * w.dot(u)
            if bend.dot(n) < 0: n = -n
            for d in range(5):
                for j, k in enumerate((0, 1, 2) if d == 0 else (1, 2, 3)):
                    bn = nm('Finger%d%d' % (d, k))
                    if not bn or bn in drive: continue
                    nx, pv = nm('Finger%d%d' % (d, k + 1)), nm('Finger%d%d' % (d, k - 1))
                    fd = (hp('Finger%d%d' % (d, k + 1)) - hp('Finger%d%d' % (d, k))) if nx else \
                         (hp('Finger%d%d' % (d, k)) - hp('Finger%d%d' % (d, k - 1))) if pv else along
                    ax = fd.normalized().cross(n)
                    if ax.length < 1e-6: continue
                    loc_ax = (nrm(t_rest[bn]).inverted() @ ax).normalized()
                    fixed[bn] = Matrix.Rotation(math.radians(ang[0 if d == 0 else 1][j]), 4, loc_ax)    # figlio mappato piu' vicino (per la direzione dell'osso)
    def mapped_child(b):
        q = list(b.children)
        while q:
            c = q.pop(0)
            if c.name in drive: return c
            q += list(c.children)
        return None
    # --- 1) riposo allineato A[b] (solo rotazioni, nel mondo)
    A, carry = {}, {}
    for b in order:
        par = b.parent.name if b.parent else None
        Cq = carry[par] if par else Matrix.Identity(3)        # rotazione portata dai padri
        base = Cq @ nrm(t_rest[b.name])
        Q = Matrix.Identity(3)
        if b.name in drive:
            c = mapped_child(b)
            sb = src.data.bones[drive[b.name]]
            if c is not None:
                sc_ = src.data.bones[drive[c.name]]
                sd = (s_rest[sc_.name].translation - s_rest[sb.name].translation)
                td = Cq @ (t_rest[c.name].translation - t_rest[b.name].translation)
                if sd.length > 1e-4 and td.length > 1e-4:
                    Q = td.normalized().rotation_difference(sd.normalized()).to_matrix()
        A[b.name] = Q @ base
        carry[b.name] = Q @ Cq
    # --- scala e riferimento per lo spostamento del bacino
    sh = s_rest[SB['Hips']].translation
    sfoot = min(s_rest[SB[k]].translation.z for k in ('LeftFoot', 'RightFoot'))
    tp = t_rest[TB['SKEL_Pelvis']].translation
    tfoot = min(t_rest[TB[k]].translation.z for k in ('SKEL_L_Foot', 'SKEL_R_Foot'))
    k_leg = (tp.z - tfoot) / max(sh.z - sfoot, 1e-3)
    root = order[0]
    # --- 2) frame per frame
    act = src.animation_data.action
    f0, f1 = (int(round(v)) for v in act.frame_range)
    # Rokoko & co.: il primo frame e' spesso la posa di riposo (T-pose di riferimento) e il secondo no -> si salta
    def off_rest(f):                                          # quanto la posa si allontana dal riposo (gradi, osso peggiore)
        sc.frame_set(f)
        return max(math.degrees(min(d, 2 * math.pi - d)) for d in
                   (src.pose.bones[s].matrix.to_quaternion().rotation_difference(src.data.bones[s].matrix_local.to_quaternion()).angle
                    for s in set(drive.values())))
    sc['rdrb_tpose_skipped'] = False
    if f1 - f0 > 3 and off_rest(f0) < 3 and off_rest(f0 + 1) > 20: f0 += 1; sc['rdrb_tpose_skipped'] = True
    if not src_fps: src_fps = sc.get('rdrb_src_fps') or sc.render.fps / sc.render.fps_base
    tgt.animation_data_create(); tgt.animation_data.action = bpy.data.actions.new(act.name + '_rdr')
    # campiona per tempo: frame sorgente = f0 + i * src_fps / 30 (vale per 24, 25, 30, 60, 120 fps)
    nf = int(math.floor((f1 - f0) * fps / src_fps + 1e-6)) + 1
    frames = [f0 + i * src_fps / fps for i in range(nf)]
    for o in tgt.pose.bones: o.rotation_mode = 'XYZ'
    keys = []
    for i, f in enumerate(frames):
        sc.frame_set(int(math.floor(f)), subframe=f - math.floor(f))
        sw = {s: Mw @ src.pose.bones[s].matrix for s in set(drive.values())}
        Dq = {r: (nrm(sw[s]) @ nrm(s_rest[s]).inverted()).to_quaternion() for r, s in drive.items()}
        Wt, basis = {}, {}
        for b in order:
            par = b.parent.name if b.parent else None
            rest_rel = (t_rest[par].inverted() @ t_rest[b.name]) if par else t_rest[b.name]
            P = (Wt[par] @ rest_rel) if par else rest_rel.copy()
            if b is root:
                d = (sw[SB['Hips']].translation - sh) * k_leg
                if in_place: d.x = d.y = 0.0
                P = Matrix.Translation(P.translation + d) @ nrm(P).to_4x4()
            if b.name in drive or b.name in blend:
                if b.name in drive: D = Dq[b.name].to_matrix()
                else:
                    lo, hi, w = blend[b.name]; D = Dq[lo].slerp(Dq[hi], w).to_matrix()
                W = Matrix.Translation(P.translation) @ (D @ A[b.name]).to_4x4()
            elif b.name in fixed:
                W = ((Wt[par] @ rest_rel) if par else rest_rel) @ fixed[b.name]
            else:
                W = P
            Wt[b.name] = W
            if b.name in drive or b.name in blend or b.name in fixed or b is root:
                base = (Wt[par] @ rest_rel) if par else rest_rel
                basis[b.name] = base.inverted() @ W
        keys.append(basis)
    prev = {}
    for i, basis in enumerate(keys):
        for n, m in basis.items():
            pb = tgt.pose.bones[n]
            e = m.to_euler('XYZ', prev[n]) if n in prev else m.to_euler('XYZ'); prev[n] = e
            pb.rotation_euler = e; pb.keyframe_insert('rotation_euler', frame=i)
            if n == root.name:
                pb.location = m.translation; pb.keyframe_insert('location', frame=i)
    sc.render.fps, sc.render.fps_base = fps, 1.0
    sc.frame_start, sc.frame_end = 0, len(frames) - 1
    # --- 3) piedi a terra: il piede piu' basso di tutta la clip torna all'altezza di riposo (i salti restano)
    feet = [tgt.pose.bones[TB[k]] for k in ('SKEL_L_Foot', 'SKEL_R_Foot')]
    zs = []
    for i in range(len(frames)):
        sc.frame_set(i); zs.append(min(p.head.z for p in feet))
    dz = tfoot - min(zs)
    if abs(dz) > 0.002:
        loc_d = nrm(t_rest[root.name]).inverted() @ Vector((0, 0, dz))
        pr = tgt.pose.bones[root.name]
        for i, basis in enumerate(keys):
            pr.location = basis[root.name].translation + loc_d; pr.keyframe_insert('location', frame=i)
    return len(frames), len(pairs)

# ------------------------------------------------------------------ interfaccia
def _prefs(context):
    a = context.preferences.addons.get(__name__)
    return a.preferences if a else None


class RDRB_Prefs(bpy.types.AddonPreferences):
    bl_idname = __name__
    rf_path: bpy.props.StringProperty(name="rf.exe", subtype='FILE_PATH', default=r"C:\Program Files\RedForge\rf.exe")
    game_dir: bpy.props.StringProperty(name="Cartella RDR2", subtype='DIR_PATH',
                                       default="", description="Vuota = la cerca da solo (Rockstar Launcher, Steam, Epic)")

    def draw(self, context):
        r = self.layout.row(); r.label(text="Anim to RF Bridge v%d.%d.%d  ·  by Fenixs" % bl_info['version'], icon='ARMATURE_DATA')
        self.layout.prop(self, 'rf_path'); self.layout.prop(self, 'game_dir')


class RDRB_MapItem(bpy.types.PropertyGroup):
    slot: bpy.props.StringProperty()
    label: bpy.props.StringProperty()
    bone: bpy.props.StringProperty(name="Osso sorgente", update=lambda s, c: s.__setattr__('conf', 'ok'))
    conf: bpy.props.StringProperty(default='ok')


def _poll_src(self, o): return o.type == 'ARMATURE' and 'rdr_skeleton' not in o.data


class RDRB_Settings(bpy.types.PropertyGroup):
    dictionary: bpy.props.StringProperty(name="Dizionario", default="fnx_test@clip")
    clip: bpy.props.StringProperty(name="Clip", default="clip")
    json_dir: bpy.props.StringProperty(name="Cartella json", subtype='DIR_PATH', default="//rfanim",
                                       description="Dove salvare il .rfanim.json. //rfanim = accanto al file .blend (serve averlo salvato)")
    stream_dir: bpy.props.StringProperty(name="Cartella stream", subtype='DIR_PATH', default="")
    mode: bpy.props.EnumProperty(name="Ossa da salvare", default='MOVED', items=[
        ('MOVED', "Solo quelle che muovo", "Gesti e animazioni parziali: il resto del corpo lo continua a muovere il gioco (camminata, idle)"),
        ('BODY', "Corpo intero", "Pose e animazioni complete: blocca tutto il corpo, anche le ossa ferme, cosi' l'idle del gioco non si vede"),
        ('SELECTED', "Solo le selezionate", "Solo le ossa selezionate in Pose Mode"),
        ('ALL', "Tutte (anche helper)", "Ogni osso dello scheletro, comprese le ossa tecniche: file piu' grande")])
    step: bpy.props.IntProperty(name="Una chiave ogni N frame", default=1, min=1, max=10,
                                description="1 = una chiave per frame (precisione massima). 2-3 = file piu' leggero, "
                                            "il gioco interpola in mezzo. Per pose ferme o movimenti lenti va bene anche 3")
    advanced: bpy.props.BoolProperty(name="Avanzate", default=False)
    dummy: bpy.props.BoolProperty(name="Corpo dummy", default=True,
                                  description="All'import crea un corpo semplice legato alle ossa, solo per vedere la posa (non entra nell'export)")
    in_place: bpy.props.BoolProperty(name="Sul posto", default=True,
                                     description="Toglie l'avanzamento orizzontale (balli e loop). Spento: il ped si sposta come nell'FBX")
    do_bake: bpy.props.BoolProperty(name="Crea anche il .ycd", default=True)
    source: bpy.props.PointerProperty(name="Sorgente", type=bpy.types.Object, poll=_poll_src,
                                      description="Armatura animata da cui copiare (FBX/BVH importato)")
    bones_map: bpy.props.CollectionProperty(type=RDRB_MapItem)
    detected: bpy.props.StringProperty(default="")
    show_map: bpy.props.BoolProperty(name="Abbinamenti ossa", default=False)
    preset_name: bpy.props.StringProperty(name="Nome preset", default="mio rig")
    show_fingers: bpy.props.BoolProperty(name="Mostra dita", default=False)
    loop_frames: bpy.props.IntProperty(name="Frame", default=10, min=1, max=60, description="Quanti frame finali sfumare verso il primo")
    hand_pose: bpy.props.EnumProperty(name="Dita mancanti", default='RELAXED',
        description="Posa delle dita quando la sorgente non le ha (o non sono abbinate)", items=[
        ('RELAXED', "Mano rilassata", "Dita leggermente piegate, naturale"),
        ('FIST', "Pugno", "Dita chiuse"),
        ('OPEN', "Mano aperta", "Dita dritte"),
        ('NONE', "Lascia al gioco", "Non salva le dita: le muove l'animazione del gioco")])
    src_fps: bpy.props.FloatProperty(name="FPS sorgente", default=0.0, min=0.0, max=240.0,
                                     description="0 = automatico (quelli dell'FBX importato). Mettilo a mano se l'animazione viene troppo lenta o veloce")


class RDRB_OT_import_skeleton(bpy.types.Operator):
    bl_idname = "rdrb.import_skeleton"; bl_label = "Importa scheletro RDR"
    bl_description = "Crea un'armatura con lo scheletro RDR (lo genera RedForge, oppure da un file)"
    source: bpy.props.EnumProperty(name="Scheletro", items=[
        ('male', "Uomo", "meta_base_male, generato con rf skeleton"),
        ('female', "Donna", "meta_base_female, generato con rf skeleton"),
        ('PROP', "Prop (.yft)", "Scheletro di un prop/oggetto con ossa: scegli il file .yft"),
        ('FILE', "File json", "Un json gia' esportato con rf skeleton --json")])
    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default="*.json;*.yft", options={'HIDDEN'})

    def invoke(self, context, event):
        if self.source in ('PROP', 'FILE'):
            self.filter_glob = '*.yft' if self.source == 'PROP' else '*.json'
            context.window_manager.fileselect_add(self); return {'RUNNING_MODAL'}
        return self.execute(context)

    def execute(self, context):
        try:
            if self.source == 'FILE': path, name = self.filepath, None
            else:
                p = _prefs(context)
                model = self.filepath if self.source == 'PROP' else self.source
                path = skeleton_json(model, p.rf_path if p else None, p.game_dir if p else None)
                name = 'RDR_' + os.path.splitext(os.path.basename(model))[0]
        except Exception as e:
            self.report({'ERROR'}, str(e)); return {'CANCELLED'}
        obj = build_armature(context, path, name)
        if context.scene.rdrb.dummy: build_dummy(context, obj)
        context.view_layer.objects.active = obj
        self.report({'INFO'}, "Armatura %s: %d ossa" % (obj.name, len(obj.data.bones))); return {'FINISHED'}


class RDRB_OT_import_anim(bpy.types.Operator):
    bl_idname = "rdrb.import_anim"; bl_label = "Importa .rfanim.json"
    bl_description = "Carica un'animazione RedForge sull'armatura attiva"
    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default="*.json", options={'HIDDEN'})

    @classmethod
    def poll(cls, context): return context.object and context.object.type == 'ARMATURE'
    def invoke(self, context, event): context.window_manager.fileselect_add(self); return {'RUNNING_MODAL'}

    def execute(self, context):
        d, c, n = import_anim(context, context.object, self.filepath)
        st = context.scene.rdrb; st.dictionary, st.clip = d or st.dictionary, c or st.clip
        self.report({'INFO'}, "%s / %s: %d frame" % (d, c, n)); return {'FINISHED'}


class RDRB_OT_export(bpy.types.Operator):
    bl_idname = "rdrb.export"; bl_label = "Esporta animazione"
    bl_description = "Scrive il .rfanim.json (range della scena, 30 fps) e, se attivo, crea il .ycd con rf anim-bake"

    @classmethod
    def poll(cls, context): return context.object and context.object.type == 'ARMATURE'

    def execute(self, context):
        st = context.scene.rdrb
        if '@' not in st.dictionary: self.report({'ERROR'}, "Il dizionario deve essere tipo prefisso@nome"); return {'CANCELLED'}
        jdir = bpy.path.abspath(st.json_dir)
        if not st.json_dir.strip() or (st.json_dir.startswith('//') and not bpy.data.filepath):
            self.report({'ERROR'}, "Scegli la 'Cartella json' nel pannello (oppure salva prima il file .blend)"); return {'CANCELLED'}
        jp =os.path.join(jdir, st.clip + '.rfanim.json')
        if context.object.mode == 'EDIT': bpy.ops.object.mode_set(mode='POSE')
        n = export_anim(context, context.object, jp, st.dictionary, st.clip, st.mode, st.step)
        msg = "%d ossa -> %s" % (n, jp)
        gap, gb = loop_gap(context, context.object)
        if gap > 3: self.report({'WARNING'}, "Se e' un loop, salta di %.0f gradi su %s: usa 'Chiudi il loop'" % (gap, gb))
        if st.do_bake:
            if not st.stream_dir.strip() or (st.stream_dir.startswith('//') and not bpy.data.filepath):
                self.report({'ERROR'}, "Scegli la 'Cartella stream' (la cartella stream della tua risorsa)"); return {'CANCELLED'}
            p = _prefs(context)
            ok, txt = bake(jp, bpy.path.abspath(st.stream_dir), p.rf_path if p else None, p.game_dir if p else None)
            print(txt)
            if not ok: self.report({'ERROR'}, "rf anim-bake: " + txt[-300:]); return {'CANCELLED'}
            msg += " | %s.ycd creato" % st.dictionary
        self.report({'INFO'}, msg); return {'FINISHED'}


class RDRB_OT_close_loop(bpy.types.Operator):
    bl_idname = "rdrb.close_loop"; bl_label = "Chiudi il loop"
    bl_description = "Sfuma gli ultimi frame verso il primo, cosi' quando l'animazione si ripete non scatta"

    def execute(self, context):
        st = context.scene.rdrb; obj = context.object
        if not obj or obj.type != 'ARMATURE': self.report({'ERROR'}, "Seleziona l'armatura RDR"); return {'CANCELLED'}
        before = loop_gap(context, obj)[0]
        try: n = close_loop(context, obj, st.loop_frames, keep_root_move=not st.in_place)
        except RuntimeError as e: self.report({'ERROR'}, str(e)); return {'CANCELLED'}
        self.report({'INFO'}, "Loop: salto da %.1f a %.1f gradi (%d curve)" % (before, loop_gap(context, obj)[0], n)); return {'FINISHED'}


class RDRB_OT_dummy(bpy.types.Operator):
    bl_idname = "rdrb.dummy"; bl_label = "Corpo dummy"
    bl_description = "Crea (o ricrea) il corpo dummy per l'armatura RDR attiva. Non entra nell'export"

    @classmethod
    def poll(cls, context):
        o = context.object
        return o and o.type == 'ARMATURE' and 'rdr_skeleton' in o.data

    def execute(self, context):
        obj = context.object; build_dummy(context, obj); context.view_layer.objects.active = obj
        return {'FINISHED'}


def _fill_map(st, mapping, conf=None):
    st.bones_map.clear()
    for slot, _, label in SLOTS:
        it = st.bones_map.add(); it.slot, it.label, it.bone = slot, label, mapping.get(slot, '')
        it.conf = (conf or {}).get(slot, 'ok')


class RDRB_OT_detect(bpy.types.Operator):
    bl_idname = "rdrb.detect"; bl_label = "Rileva ossa"
    bl_description = "Riconosce lo scheletro sorgente (Mixamo, CMU/BVH, Rokoko, Unreal, Rigify, CC, Daz, VRoid, preset tuoi) e compila gli abbinamenti"

    def execute(self, context):
        st = context.scene.rdrb
        tgt = context.object if context.object and 'rdr_skeleton' in getattr(context.object.data, 'keys', lambda: [])() else None
        src = st.source or find_source(context, tgt)
        if not src: self.report({'ERROR'}, "Scegli l'armatura sorgente"); return {'CANCELLED'}
        st.source = src
        name, m, conf, warn = detect(src)
        _fill_map(st, m, conf); nw = sum(1 for v in conf.values() if v != 'ok')
        st.detected = '%s (%d/%d%s)' % (name, len(m), len(SLOTS), ', %d da controllare' % nw if nw else '')
        st.show_map = sum(1 for k, _, _ in SLOTS[:MAIN_SLOTS] if k in m) < MAIN_SLOTS or nw > 0
        for w in warn: self.report({'WARNING'}, w)
        self.report({'INFO'}, "Riconosciuto: " + st.detected); return {'FINISHED'}


class RDRB_OT_save_preset(bpy.types.Operator):
    bl_idname = "rdrb.save_preset"; bl_label = "Salva preset"
    bl_description = "Salva gli abbinamenti attuali: la prossima volta questo rig viene riconosciuto da solo"

    def execute(self, context):
        st = context.scene.rdrb
        p = save_preset(st.preset_name, {it.slot: it.bone for it in st.bones_map})
        self.report({'INFO'}, "Preset salvato: " + p); return {'FINISHED'}


class RDRB_OT_retarget(bpy.types.Operator):
    bl_idname = "rdrb.retarget"; bl_label = "Retarget"
    bl_description = "Trasferisce l'animazione dell'altra armatura nella scena (FBX Mixamo) sull'armatura RDR attiva"

    @classmethod
    def poll(cls, context):
        o = context.object
        return o and o.type == 'ARMATURE' and 'rdr_skeleton' in o.data

    def execute(self, context):
        tgt = context.object; src = find_source(context, tgt)
        if not src or not (src.animation_data and src.animation_data.action):
            self.report({'ERROR'}, "Scegli la Sorgente (armatura FBX/BVH animata)"); return {'CANCELLED'}
        st = context.scene.rdrb
        if st.source is not src or not len(st.bones_map):
            st.source = src; name, mp, cf, _ = detect(src); _fill_map(st, mp, cf); st.detected = '%s (%d/%d)' % (name, len(mp), len(SLOTS))
        mapping = {it.slot: it.bone for it in st.bones_map if it.bone}
        try: n, m = retarget(context, src, tgt, mapping, st.in_place, src_fps=st.src_fps or None, hand_pose=st.hand_pose)
        except Exception as e: self.report({'ERROR'}, str(e)); return {'CANCELLED'}
        src.hide_set(True)
        for c in src.children: c.hide_set(True)
        tp = ', primo frame (T-pose) saltato' if context.scene.get('rdrb_tpose_skipped') else ''
        self.report({'INFO'}, "Retarget: %d frame, %d ossa (sorgente %s nascosta%s)" % (n, m, src.name, tp)); return {'FINISHED'}


AUTHOR = "Fenixs"
VERSION = "%d.%d.%d" % bl_info['version']


class _Base:
    bl_space_type = 'VIEW_3D'; bl_region_type = 'UI'; bl_category = "Anim to Redm"


class RDRB_PT_panel(_Base, bpy.types.Panel):
    bl_label = "Anim to RF Bridge"

    def draw_header(self, context): self.layout.label(icon='OUTLINER_OB_ARMATURE')

    def draw(self, context):
        box = self.layout.box(); col = box.column(align=True)
        r = col.row(); r.alignment = 'CENTER'; r.label(text="Anim to RF Bridge", icon='ARMATURE_DATA')
        r = col.row(); r.alignment = 'CENTER'; r.enabled = False; r.label(text="by %s  ·  v%s" % (AUTHOR, VERSION))


class RDRB_PT_skeleton(_Base, bpy.types.Panel):
    bl_label = "1 · Scheletro"; bl_parent_id = 'RDRB_PT_panel'

    def draw_header(self, context): self.layout.label(icon='BONE_DATA')

    def draw(self, context):
        l = self.layout; st = context.scene.rdrb
        row = l.row(align=True); row.scale_y = 1.3
        row.operator('rdrb.import_skeleton', text="Uomo", icon='USER').source = 'male'
        row.operator('rdrb.import_skeleton', text="Donna", icon='USER').source = 'female'
        row = l.row(align=True)
        row.operator('rdrb.import_skeleton', text="Prop (.yft)", icon='OBJECT_DATA').source = 'PROP'
        row.operator('rdrb.import_skeleton', text="File json", icon='FILE').source = 'FILE'
        row = l.row(align=True); row.prop(st, 'dummy'); row.operator('rdrb.dummy', text="Ricrea", icon='OUTLINER_OB_MESH')
        l.operator('rdrb.import_anim', icon='IMPORT')


class RDRB_PT_retarget(_Base, bpy.types.Panel):
    bl_label = "2 · Retarget FBX / BVH"; bl_parent_id = 'RDRB_PT_panel'; bl_options = {'DEFAULT_CLOSED'}

    def draw_header(self, context): self.layout.label(icon='MOD_ARMATURE')

    def draw(self, context):
        l = self.layout; st = context.scene.rdrb
        l.prop(st, 'source')
        r = l.row(align=True); r.operator('rdrb.detect', icon='VIEWZOOM')
        if st.detected: r.label(text=st.detected)
        if len(st.bones_map):
            l.prop(st, 'show_map', icon='TRIA_DOWN' if st.show_map else 'TRIA_RIGHT', emboss=False)
            if st.show_map and st.source:
                l.prop(st, 'show_fingers')
                col = l.box().column(align=True)
                for it in (st.bones_map if st.show_fingers else list(st.bones_map)[:MAIN_SLOTS]):
                    row = col.row(align=True); row.alert = not it.bone
                    row.label(text=it.label, icon='ERROR' if not it.bone else ('QUESTION' if it.conf != 'ok' else 'CHECKMARK')); row.prop_search(it, 'bone', st.source.data, 'bones', text='')
                r = l.row(align=True); r.prop(st, 'preset_name', text=''); r.operator('rdrb.save_preset', icon='FILE_TICK')
        r = l.row(align=True); r.scale_y = 1.3
        r.operator('rdrb.retarget', icon='PLAY'); r.prop(st, 'in_place', toggle=True)
        l.prop(st, 'hand_pose')


class RDRB_PT_export(_Base, bpy.types.Panel):
    bl_label = "3 · Esporta"; bl_parent_id = 'RDRB_PT_panel'

    def draw_header(self, context): self.layout.label(icon='EXPORT')

    def draw(self, context):
        l = self.layout; st = context.scene.rdrb; sc = context.scene
        r = l.row(); r.enabled = False
        r.label(text="Frame %d-%d  (%d, 30 fps)" % (sc.frame_start, sc.frame_end, sc.frame_end - sc.frame_start + 1), icon='TIME')
        for p in ('dictionary', 'clip', 'mode', 'do_bake'): l.prop(st, p)
        l.prop(st, 'json_dir')
        if st.do_bake: l.prop(st, 'stream_dir')
        l.prop(st, 'advanced', icon='TRIA_DOWN' if st.advanced else 'TRIA_RIGHT', emboss=False)
        if st.advanced:
            l.prop(st, 'step'); l.prop(st, 'src_fps')
        r = l.row(align=True); r.operator('rdrb.close_loop', icon='FILE_REFRESH'); r.prop(st, 'loop_frames')
        r = l.row(); r.scale_y = 1.5; r.operator('rdrb.export', icon='EXPORT')

CLASSES = (RDRB_Prefs, RDRB_MapItem, RDRB_Settings, RDRB_OT_import_skeleton, RDRB_OT_import_anim, RDRB_OT_export, RDRB_OT_dummy, RDRB_OT_close_loop, RDRB_OT_detect, RDRB_OT_save_preset, RDRB_OT_retarget, RDRB_PT_panel, RDRB_PT_skeleton, RDRB_PT_retarget, RDRB_PT_export)


def register():
    for c in CLASSES: bpy.utils.register_class(c)
    bpy.types.Scene.rdrb = bpy.props.PointerProperty(type=RDRB_Settings)


def unregister():
    del bpy.types.Scene.rdrb
    for c in reversed(CLASSES): bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
