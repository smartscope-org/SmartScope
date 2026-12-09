"""Data and helpers for the grid report "Gallery" tab.

Builds one compact payload with every completed high mag of a grid, plus the
positions needed to highlight it on the atlas, its square and its medium-mag
(hole) image. Everything is fetched with a constant number of queries using
.values(), so the cost does not grow per high mag.
"""
import os
import gzip
import json
import logging
from math import floor, sqrt

from django.contrib.contenttypes.models import ContentType
from django.http import HttpResponse
from django.template.loader import render_to_string

from Smartscope.core.models import (AutoloaderGrid, AtlasModel, SquareModel, HoleModel,
                                    HighMagModel, Finder)
from Smartscope.lib.image.smartscope_storage import SmartscopeStorage

logger = logging.getLogger(__name__)

THUMB_HEIGHT = 256

HM_FIELDS = ['hm_id', 'name', 'number', 'hole_id', 'defocus', 'ctffit', 'astig', 'angast',
             'ice_thickness', 'offset', 'pixel_size', 'frames', 'completion_time']


def render_highmag_card(hm: HighMagModel, classifier) -> str:
    """Render holecard.html for one high mag. Shared by the Report tab and the Gallery."""
    context = dict(
        hole=hm,
        classifier=classifier,
        # images are referenced by URL and lazy-loaded by the browser instead of base64-embedded
        svg=hm.svg(href=hm.image_url('png')).as_svg(),
        ctf_url=hm.image_url('ctf'),
    )
    return render_to_string('holecard.html', context)


def is_aws_directory(directory: str) -> bool:
    return not (os.path.isabs(directory) or directory.startswith('.'))


def thumbnail_path(instance) -> str:
    return os.path.join(instance.working_dir, 'pngs', 'thumbs', f'{instance.name}.webp')


def get_or_create_thumbnail(instance) -> str:
    """Return the path of a small webp of the instance's png, writing it the first time."""
    path = thumbnail_path(instance)
    if os.path.isfile(path):
        return path
    from PIL import Image
    source = str(instance.png)
    with Image.open(source) as img:
        if img.height > THUMB_HEIGHT:
            width = max(1, round(img.width * THUMB_HEIGHT / img.height))
            img = img.resize((width, THUMB_HEIGHT), Image.LANCZOS)
        if img.mode not in ('L', 'RGB', 'RGBA'):
            img = img.convert('L')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f'{path}.{os.getpid()}.tmp'
        img.save(tmp, format='WEBP', quality=80)
        os.replace(tmp, path)
    return path


def _latest_finders(model, ids) -> dict:
    """Newest finder (x, y) per object id, in one query."""
    if not ids:
        return {}
    ct = ContentType.objects.get_for_model(model)
    out = {}
    rows = Finder.objects.filter(content_type=ct, object_id__in=list(ids))\
        .order_by('object_id', '-created_at').values_list('object_id', 'x', 'y')
    for object_id, x, y in rows:
        out.setdefault(object_id, (x, y))
    return out


class _Urls:
    """Image URLs that match what the models' png/ctf_img/image_url would give, without
    instantiating a model per row."""

    def __init__(self, grid: AutoloaderGrid):
        self.directory = grid.directory
        self.aws = is_aws_directory(self.directory)
        self.storage = SmartscopeStorage() if self.aws else None

    def png(self, viewset, pk, name):
        if self.aws:
            return self.storage.url(os.path.join(self.directory, 'pngs', f'{name}.png'))
        return f'/api/{viewset}/{pk}/image/?kind=png'

    def ctf(self, pk, name):
        if self.aws:
            return self.storage.url(os.path.join(self.directory, name, 'ctf.png'))
        return f'/api/highmag/{pk}/image/?kind=ctf'

    def thumb(self, pk, name):
        if self.aws:
            return self.png('highmag', pk, name)
        return f'/api/highmag/{pk}/image/?kind=thumb'


def json_response(request, data) -> HttpResponse:
    """Compact JSON, gzipped when the browser accepts it (nginx does not compress here)."""
    body = json.dumps(data, separators=(',', ':'), default=str).encode()
    response = HttpResponse(content_type='application/json')
    if 'gzip' in request.META.get('HTTP_ACCEPT_ENCODING', '') and len(body) > 1024:
        body = gzip.compress(body, compresslevel=5)
        response['Content-Encoding'] = 'gzip'
    response['Vary'] = 'Accept-Encoding'
    response.content = body
    return response


def _num(value, digits=None):
    if value is None:
        return None
    return round(value, digits) if digits is not None else value


def gallery_data(grid: AutoloaderGrid) -> dict:
    urls = _Urls(grid)

    atlas = AtlasModel.objects.filter(grid_id=grid).values(
        'atlas_id', 'name', 'shape_x', 'shape_y').first()

    hms = list(HighMagModel.objects.filter(grid_id=grid, status='completed').values(*HM_FIELDS))
    hole_ids = {hm['hole_id'] for hm in hms}

    hole_fields = ('hole_id', 'name', 'number', 'square_id', 'bis_group', 'bis_type',
                   'radius', 'shape_x', 'shape_y', 'pixel_size')
    holes = {h['hole_id']: h for h in HoleModel.objects.filter(hole_id__in=hole_ids).values(*hole_fields)}

    # The medium-mag image of a BIS group is the group's center hole.
    groups = {(h['square_id'], h['bis_group']) for h in holes.values() if h['bis_group'] is not None}
    centers = {}
    if groups:
        square_ids = {sq for sq, _ in groups}
        group_names = {g for _, g in groups}
        for h in HoleModel.objects.filter(grid_id=grid, square_id__in=square_ids, bis_group__in=group_names,
                                          bis_type='center').values(*hole_fields):
            centers[(h['square_id'], h['bis_group'])] = h['hole_id']
            holes.setdefault(h['hole_id'], h)

    square_ids = {h['square_id'] for h in holes.values()}
    squares = {s['square_id']: s for s in SquareModel.objects.filter(square_id__in=square_ids).values(
        'square_id', 'name', 'number', 'area', 'shape_x', 'shape_y')}

    hm_finders = _latest_finders(HighMagModel, [hm['hm_id'] for hm in hms])
    hole_finders = _latest_finders(HoleModel, holes.keys())
    square_finders = _latest_finders(SquareModel, squares.keys())

    hole_size = grid.holeType.hole_size if grid.holeType_id and grid.holeType.hole_size is not None else 1.0

    out_squares = {}
    for pk, s in squares.items():
        x, y = square_finders.get(pk, (None, None))
        out_squares[pk] = dict(
            number=s['number'], w=s['shape_y'], h=s['shape_x'],
            url=urls.png('squares', pk, s['name']),
            x=x, y=y, size=floor(sqrt(s['area'])) if s['area'] else None)

    out_holes = {}
    for pk, h in holes.items():
        x, y = hole_finders.get(pk, (None, None))
        # radius of a high-mag exposure circle on this hole's medium-mag image (as in HoleModel.svg)
        hm_r = (hole_size / 2) / (h['pixel_size'] / 10_000) if h['pixel_size'] else None
        out_holes[pk] = dict(
            number=h['number'], square=h['square_id'], w=h['shape_y'], h=h['shape_x'],
            url=urls.png('holes', pk, h['name']),
            x=x, y=y, r=h['radius'], hm_r=hm_r)

    out_hms = []
    for hm in hms:
        hole = holes.get(hm['hole_id'])
        if hole is None:
            continue
        mm_hole = hm['hole_id']
        if hole['bis_group'] is not None:
            mm_hole = centers.get((hole['square_id'], hole['bis_group']), mm_hole)
        x, y = hm_finders.get(hm['hm_id'], (None, None))
        out_hms.append(dict(
            id=hm['hm_id'], hole=hm['hole_id'], mm_hole=mm_hole, square=hole['square_id'],
            label=f"{hole['number']}-{hm['number']}", hole_number=hole['number'], number=hm['number'],
            x=x, y=y,
            defocus=_num(hm['defocus'], 0), ctffit=_num(hm['ctffit'], 2), astig=_num(hm['astig'], 0),
            angast=_num(hm['angast'], 0), ice_thickness=hm['ice_thickness'], offset=_num(hm['offset'], 2),
            pixel_size=_num(hm['pixel_size'], 3), frames=hm['frames'],
            completion_time=hm['completion_time'].isoformat() if hm['completion_time'] else None,
        ))
        if urls.aws:
            # local thumbnails are built by the browser from the id: /api/highmag/<id>/image/?kind=thumb
            out_hms[-1]['thumb'] = urls.thumb(hm['hm_id'], hm['name'])

    return dict(
        grid_id=grid.grid_id,
        atlas=dict(id=atlas['atlas_id'], w=atlas['shape_y'], h=atlas['shape_x'],
                   url=urls.png('atlas', atlas['atlas_id'], atlas['name'])) if atlas else None,
        squares=out_squares,
        holes=out_holes,
        highmags=out_hms,
    )
