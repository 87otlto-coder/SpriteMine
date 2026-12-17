import json
import shutil
import wave
from pathlib import Path
import pytest
from PIL import Image
from spritemine import asset_library as a


def fixture(root):
    for folder in ('stage','stage_export','map','audio'):
        (root/folder).mkdir()
    def save(path, data):
        (root/path).write_text(json.dumps(data), encoding='utf-8')
    for path in ('stage/tile.png','stage_export/scene.gif','map/world1_4x.gif'):
        Image.new('RGB',(8,8),'red').save(root/path)
    with wave.open(str(root/'audio/world_1_loop.wav'),'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b'\0'*160)
    save('stage/recipe.json',{'assets':{'tile':{'file':'tile.png','sha256':a.digest(root/'stage/tile.png'),'provenance':{'rom_sha256':'test'}}}})
    save('stage_export/ground_export_verification.json',{'gif_sha256':a.digest(root/'stage_export/scene.gif')})
    save('map/manifest.json',{'files':{'world1_4x.gif':a.digest(root/'map/world1_4x.gif')},'rom_sha256':'test','source_prg_offsets_excluding_header':{},'limitations':[]})
    save('audio/manifest.json',{'rom_sha256':'test','requests':[{'name':'world_1','display_name':'World 1 — Map Theme','category':'music','queue':1269,'value':1,'status':'test','exports':[{'file':'world_1_loop.wav','sha256':a.digest(root/'audio/world_1_loop.wav')}]},{'name':'resume','category':'effect','status':'silent','exports':[]}]})


def test_catalog(tmp_path):
    fixture(tmp_path)
    c=a.write_library(tmp_path)
    assert len(c['assets'])==4 and c['unavailable'][0]['id']=='audio:resume'
    assert c==a.write_library(tmp_path)
    assert 'World 1 — Map Theme' in (tmp_path/'index.html').read_text(encoding='utf-8')
    assert a.resolve_composition(c,a.load(tmp_path,'composition.json'))[0]['kind']=='animation'


def test_tampered_file(tmp_path):
    fixture(tmp_path);(tmp_path/'audio/world_1_loop.wav').write_bytes(b'changed')
    with pytest.raises(ValueError,match='Hash mismatch'): a.build(tmp_path)


def test_path_escape(tmp_path):
    p=tmp_path/'root';p.mkdir();(tmp_path/'outside').touch()
    with pytest.raises(ValueError,match='unsafe'): a.inside(p,'../outside')


def test_wrong_composition_kind(tmp_path):
    fixture(tmp_path);c=a.build(tmp_path)
    with pytest.raises(ValueError,match='requires animation'): a.resolve_composition(c,{'schema':1,'visual':'stage:tile','audio':'audio:world_1_loop.wav'})


def test_mixed_rom(tmp_path):
    fixture(tmp_path);p=tmp_path/'audio/manifest.json';d=json.loads(p.read_text());d['rom_sha256']='wrong';p.write_text(json.dumps(d))
    with pytest.raises(ValueError,match='Mixed ROM'): a.build(tmp_path)


def edit(root, path, fn):
    p=root/path; d=json.loads(p.read_text()); fn(d); p.write_text(json.dumps(d))


def test_duplicate_id(tmp_path):
    fixture(tmp_path)
    edit(tmp_path,'audio/manifest.json',lambda d:d['requests'][0]['exports'].append(dict(d['requests'][0]['exports'][0])))
    with pytest.raises(ValueError,match='Duplicate ID'): a.build(tmp_path)


def test_same_file_two_ids(tmp_path):
    fixture(tmp_path)
    edit(tmp_path,'map/manifest.json',lambda d:d['files'].update({'../map/world1_4x.gif':d['files']['world1_4x.gif']}))
    with pytest.raises(ValueError,match='Duplicate file'): a.build(tmp_path)


def test_missing_file(tmp_path):
    fixture(tmp_path); (tmp_path/'map/world1_4x.gif').unlink()
    with pytest.raises(ValueError,match='Missing or unsafe'): a.build(tmp_path)


def test_absolute_path(tmp_path):
    fixture(tmp_path)
    with pytest.raises(ValueError,match='absolute'): a.inside(tmp_path,str((tmp_path/'map/world1_4x.gif').resolve()))


def test_symlink_escape(tmp_path):
    root=tmp_path/'root'; root.mkdir(); fixture(root)
    outside=tmp_path/'secret.gif'; Image.new('RGB',(8,8),'blue').save(outside)
    (root/'map/world1_4x.gif').unlink()
    try: (root/'map/world1_4x.gif').symlink_to(outside)
    except OSError: pytest.skip('symlinks unavailable')
    with pytest.raises(ValueError,match='unsafe'): a.build(root)


@pytest.mark.parametrize('path,fn,match',[
    ('map/manifest.json',lambda d:d.pop('files'),'Malformed manifest'),
    ('audio/manifest.json',lambda d:d.pop('requests'),'Malformed manifest'),
    ('stage/recipe.json',lambda d:d['assets']['tile'].pop('sha256'),'Malformed manifest'),
])
def test_missing_manifest_keys(tmp_path,path,fn,match):
    fixture(tmp_path); edit(tmp_path,path,fn)
    with pytest.raises(ValueError,match=match): a.build(tmp_path)


def test_invalid_json(tmp_path):
    fixture(tmp_path); (tmp_path/'map/manifest.json').write_text('{oops')
    with pytest.raises(ValueError,match='Invalid JSON'): a.build(tmp_path)


def test_corrupt_wav_and_image(tmp_path):
    fixture(tmp_path); w=tmp_path/'audio/world_1_loop.wav'; w.write_bytes(b'not a wav')
    edit(tmp_path,'audio/manifest.json',lambda d:d['requests'][0]['exports'][0].update(sha256=a.digest(w)))
    with pytest.raises(ValueError,match='Unreadable'): a.build(tmp_path)
    root=tmp_path/'r2'; root.mkdir(); fixture(root)
    g=root/'stage/tile.png'; g.write_bytes(b'not a png')
    edit(root,'stage/recipe.json',lambda d:d['assets']['tile'].update(sha256=a.digest(g)))
    with pytest.raises(ValueError,match='Unreadable'): a.build(root)


def test_deterministic_outputs(tmp_path):
    fixture(tmp_path); a.write_library(tmp_path)
    first=[(tmp_path/n).read_bytes() for n in ('catalog.json','composition.json','index.html')]
    a.write_library(tmp_path)
    assert first==[(tmp_path/n).read_bytes() for n in ('catalog.json','composition.json','index.html')]


def test_export_video_refuses_bad_output(tmp_path):
    root=tmp_path/'root'; root.mkdir(); fixture(root); a.write_library(root)
    with pytest.raises(ValueError,match='outside the library root'): a.export_video(root,root/'out.mp4',1)
    with pytest.raises(ValueError,match='outside the library root'): a.export_video(root,root/'map/world1_4x.gif',1)
    existing=tmp_path/'exists.mp4'; existing.write_bytes(b'x')
    with pytest.raises(FileExistsError): a.export_video(root,existing,1)
    with pytest.raises(ValueError,match='Duration'): a.export_video(root,tmp_path/'o.mp4',0)
    assert existing.read_bytes()==b'x'


@pytest.mark.skipif(shutil.which('ffmpeg') is None,reason='ffmpeg not installed')
def test_export_video(tmp_path):
    root=tmp_path/'root'; root.mkdir(); fixture(root); a.write_library(root)
    out=tmp_path/'preview.mp4'; a.export_video(root,out,1)
    assert out.stat().st_size>0


def test_audio_loop_settings_in_library(tmp_path):
    fixture(tmp_path)
    c=a.write_library(tmp_path)
    e=next(x for x in c['assets'] if x['id']=='audio:world_1_loop.wav')
    assert e['provenance']['label']=='captured' and e['provenance']['loop_settings']['loop']['source']=='none'
    assert 'data-loop=' in (tmp_path/'index.html').read_text(encoding='utf-8')
    (tmp_path/'audio/loops_override.json').write_text(json.dumps({'schema':1,'assets':{'world_1_loop.wav':{'enabled':True}}}))
    e=next(x for x in a.write_library(tmp_path)['assets'] if x['id']=='audio:world_1_loop.wav')
    assert e['provenance']['loop_settings']['loop']['source']=='user'


def test_apu_trace_loops_reach_provenance(tmp_path):
    fixture(tmp_path)
    edit(tmp_path,'audio/manifest.json',lambda d:(d['requests'][0].update(loop={'inferred_game_ticks':3073}),d['requests'][0]['exports'][0].update(samples_per_channel=3_000_000)))
    (tmp_path/'audio/apu_loops.json').write_text(json.dumps({'schema':1,'play_period_us':16639,'loops':{'world_1':{'start_frame':9,'period_frames':3072}}}))
    e=next(x for x in a.write_library(tmp_path)['assets'] if x['id']=='audio:world_1_loop.wav')
    ls=e['provenance']['loop_settings']
    assert ls['loop']['source']=='apu-trace' and ls['trace']['period_frames']==3072 and ls['label']=='captured'
