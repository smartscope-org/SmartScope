
import logging
import plotly.express as px
from plotly.offline import get_plotlyjs, get_plotlyjs_version

from django.http import HttpResponse, HttpRequest
from django.template.response import TemplateResponse
from rest_framework.decorators import api_view
from rest_framework.response import Response

from typing import List, Optional

from Smartscope.core.data_manipulations import filter_targets, curation_labels, load_targets_with_labels
from Smartscope.core.models import AutoloaderGrid, HoleModel, SquareModel, AtlasModel
from Smartscope.core.selector_sorter import SelectorSorter, initialize_selector, save_selector_data, save_to_grid_type
from Smartscope.core.settings.worker import PLUGINS_FACTORY, CURATION_LABEL_METHODS
from Smartscope.core.svg_plots import drawSelector
from Smartscope.core.status import status
from Smartscope.core.utils.plot_utils import apply_default_style

logger =logging.getLogger(__name__)


def parse_maglevel(maglevel='square'):
    if maglevel == 'square':
        return SquareModel
    elif maglevel == 'atlas':
        return AtlasModel


def set_transparent_background(fig):
    fig.update_layout({
        'plot_bgcolor': 'rgba(0, 0, 0, 0)',
        'paper_bgcolor': 'rgba(0, 0, 0, 0)',
        })
    return fig

# def plot_bars_selector(selector_sorter:SelectorSorter):
#     data = list(selector_sorter.values)
#     fig = px.histogram(x=data, nbins=int(abs(min(data) - max(data))), labels={'x': 'Values', 'color': 'Clusters'})
#     # layout = go.Layout(title='Selector distribution', xaxis=dict(title='Labels'), yaxis=dict(title='Values'), showlegend=False)
#     # fig = go.Figure(data=[trace], layout=layout)
#     fig.add_vline(x=selector_sorter.limits[0], line_width=3, line_color="black")
#     fig.add_vline(x=selector_sorter.limits[1], line_width=3, line_color="black")
#     fig = set_transparent_background(fig)
#     return fig.to_html(full_html=False, config = {'displayModeBar': False})

GOOD_COLOR = '#2ca02c'
BAD_COLOR = '#d62728'
NONE_COLOR = '#999999'


def rejected_by_other_filters(grid:AutoloaderGrid, targets, selector:str, maglevel) -> List[bool]:
    """For each target, whether the selection score string (see filter_targets) already contains
    a '0' once this selector's own contribution is left out, i.e. the target is rejected by the
    stage range, a classifier, another selector or the clustering, whatever this selector's limits are.
    A target is then good iff it is not rejected here and this selector's class is not 0."""
    limits_kwargs = {}
    if maglevel is AtlasModel:
        detector = grid.session_id.detector_id
        limits_kwargs['offset_x'] = detector.atlas_to_search_offset_x
        limits_kwargs['offset_y'] = detector.atlas_to_search_offset_y
    filtered = filter_targets(grid, targets, exclude_selectors=[selector], **limits_kwargs)
    return ['0' in score for score in filtered]


def target_curation(grid:AutoloaderGrid, targets, maglevel) -> List[Optional[str]]:
    """Curation of each target: 'good' if any curation label on the hole (or its high-mag images) has a
    plugin class value > 0, 'bad' if all are <= 0, None if not curated.
    At atlas level the targets are squares, so labels are rolled up per square."""
    labels = curation_labels(grid, level='square' if maglevel is AtlasModel else 'hole')
    return [None if t.pk not in labels else ('good' if labels[t.pk] else 'bad') for t in targets]


def point_color(value, selector_class, rejected_by_others, curation):
    """Bad if the selection rejects it ('0' in its score string) or its micrographs are curated bad;
    good only if selected and curated good; None (grey) if selected but not curated, or no value."""
    if value is None:
        return NONE_COLOR
    if selector_class == 0 or rejected_by_others or curation == 'bad':
        return BAD_COLOR
    return GOOD_COLOR if curation == 'good' else NONE_COLOR


def plot_scatter_selector(selector_sorter:SelectorSorter, others_rejected:List[bool], curation:List[Optional[str]]):
    data = list(selector_sorter.values)
    low, high = selector_sorter.limits
    colors = list(map(point_color, data, selector_sorter.classes, others_rejected, curation))
    # WebGL: 14k points draw and restyle (slider, hover highlight) much faster than SVG markers.
    fig = px.scatter(y=data, labels={'x': 'Holes','y': 'Selector Value', 'color': 'Clusters'}, render_mode='webgl')
    fig.update_traces(marker=dict(color=colors))
    fig.add_hrect(y0=low, y1=high, fillcolor=GOOD_COLOR, opacity=0.12, line_width=0)
    fig = apply_default_style(fig)
    # No fixed height: the plot fills its container in selector_view.html, which shares the window
    # height with the example squares; 'responsive' redraws it when the window is resized.
    # plotly.js itself is loaded once by base.html (see plotly_js), not inlined here.
    return fig.to_html(full_html=False, include_plotlyjs=False, config = {'displayModeBar': False, 'responsive': True},
                       default_height='100%', div_id='selectorPlot')

def draw_selector_image(selector:str, grid:AutoloaderGrid,maglevel=SquareModel, num_to_plot=3):
    """SVGs of a few random completed images with their targets outlined, and the pks of those targets."""
    objs = maglevel.objects.filter(grid_id=grid, status=status.COMPLETED).order_by('?')[:num_to_plot]
    plots = []
    drawn_pks = []
    for obj in objs:
        selector_sorter = initialize_selector(grid,selector, obj.targets)
        plots.append(drawSelector(obj, selector_sorter).as_svg())
        drawn_pks += list(obj.targets.values_list('pk', flat=True))
    return plots, drawn_pks


def selector_view(request, grid_id, selector, maglevel='square'):
    logger.debug(f'Grid_id = {grid_id}, selector = {selector}, maglevel = {maglevel}')
    maglevel = parse_maglevel(maglevel)
    context = dict()
    context['grid_id'] = grid_id
    grid = AutoloaderGrid.objects.get(grid_id=grid_id)
    # One list so the sorter values and the score strings share the same target order.
    targets = load_targets_with_labels(maglevel.target_model(), grid_id)
    selector_sorter = initialize_selector(grid, selector, targets)
    # Limits are shown and saved with 2 decimals; use the rounded ones throughout.
    selector_sorter.limits = [None if l is None else round(float(l), 2) for l in selector_sorter.limits]
    others_rejected = rejected_by_other_filters(grid, targets, selector, maglevel)
    curation = target_curation(grid, targets, maglevel)
    context['selector'] = PLUGINS_FACTORY.get_plugin(selector)
    context['initial_limits'] = selector_sorter.limits
    context['values_range'] = selector_sorter.values_range
    context['selector_values'] = [None if v is None else float(v) for v in selector_sorter.values]
    context['others_rejected'] = others_rejected
    context['curation'] = curation
    context['graph'] = plot_scatter_selector(selector_sorter, others_rejected, curation)
    # Proximity score on the full SimSiam embedding, against the curated targets and the ones the other
    # filters reject: independent of this selector's limits, so it shows what the selector keeps or cuts.
    mag_level = 'square' if maglevel is AtlasModel else 'hole'
    emb_version, _, emb_scores = embedding_proximity(
        grid, [t.pk for t in targets], mag_level, list(map(reference_group, curation, others_rejected)))
    context['has_embedding_scores'] = any(v is not None for v in emb_scores)
    context['embedding_scores'] = emb_scores
    context['selector_image'], drawn_pks = draw_selector_image(selector, grid, maglevel)
    # Keyed by target pk, for colouring the square images (their rectangles carry the pk as id).
    # Only the targets drawn in those images are needed.
    drawn_pks = set(drawn_pks)
    context['target_state_by_id'] = {str(t.pk): [r, c, e] for t, r, c, e in zip(targets, others_rejected, curation, emb_scores)
                                     if t.pk in drawn_pks}
    return TemplateResponse(request, 'selector_view.html', context)



UNPREDICTED_COLOR = '#b0b0b0'


def umap_coordinates(grid:AutoloaderGrid, pks:List[str], mag_level:str='hole'):
    """2D UMAP position of each target (mag_level 'hole' or 'square') from the last SimSiam clustering,
    as two lists aligned with pks (None for targets embedded after that clustering, or with no UMAP)."""
    from Smartscope.sim_siam.plugin import SimSiamEmbedding
    try:
        clusters = SimSiamEmbedding().load_clusters(grid, mag_level, columns=['umap'])
    except Exception:
        logger.exception(f'Could not read the SimSiam UMAP for grid {grid.grid_id}')
        clusters = None
    umap_by_pk = {} if clusters is None else clusters['umap'].to_dict()
    xs, ys = [], []
    for pk in pks:
        point = umap_by_pk.get(pk)
        if point is None or not hasattr(point, '__len__') or len(point) != 2:  # a few-holes clustering stores 0
            xs.append(None); ys.append(None)
        else:
            xs.append(round(float(point[0]), 3)); ys.append(round(float(point[1]), 3))
    return xs, ys


# UMAP groups, in trace order. The page fills the traces (umap_view.html), so it can show only the
# completed targets and move a target to its group when it is curated from the plot.
UMAP_GROUPS = [
    # Coloured on the page by the proximity score (RdYlGn), grey when there is nothing to score against.
    ('unpredicted', 'Unpredicted', dict(color=UNPREDICTED_COLOR, size=5, colorscale='RdYlGn', cmin=0, cmax=1,
                                        showscale=False,
                                        colorbar=dict(title=dict(text='Score', side='right'), thickness=12,
                                                      tickvals=[0, 0.5, 1],
                                                      ticktext=['Near bad', 'Equidistant', 'Near good']))),
    ('rejected', 'Rejected by the selection', dict(color=BAD_COLOR, size=5)),
    ('good', 'Curated good', dict(color=GOOD_COLOR, size=12, symbol='diamond', line=dict(color='black', width=1.5))),
    ('bad', 'Curated bad', dict(color=BAD_COLOR, size=12, symbol='diamond', line=dict(color='black', width=1.5))),
]


def plot_umap():
    """Empty UMAP figure: one trace per group of UMAP_GROUPS (legend shows counts and toggles each
    group), filled by the page script."""
    import plotly.graph_objects as go
    fig = go.Figure()
    for key, name, marker in UMAP_GROUPS:
        fig.add_trace(go.Scattergl(x=[], y=[], mode='markers', name=name, hoverinfo='text', marker=marker))
    fig.update_layout(xaxis_title='UMAP 1', yaxis_title='UMAP 2', showlegend=True)
    fig = apply_default_style(fig)
    fig.update_layout(margin=dict(r=110))  # room for the score colour bar
    return fig.to_html(full_html=False, include_plotlyjs=False, config={'displayModeBar': False, 'responsive': True},
                       default_height='100%', div_id='umapPlot')


def completed_highmags(grid:AutoloaderGrid) -> dict:
    """hole pk -> its completed high-mag ids, in shot order."""
    from Smartscope.core.models import HighMagModel
    shots = {}
    for hole, hm in (HighMagModel.objects.filter(grid_id=grid, status=status.COMPLETED)
                     .order_by('number').values_list('hole_id', 'hm_id')):
        shots.setdefault(hole, []).append(hm)
    return shots


def curation_classes(method:str) -> dict:
    """Curation class name (as the hole card's rating menu shows it) -> 'good' or 'bad'."""
    classes = PLUGINS_FACTORY.get_plugin(method).classes
    return {c.name: 'good' if c.value > 0 else 'bad' for c in classes.values()}


_embeddings_cache = {}

def normalized_embeddings(grid:AutoloaderGrid, mag_level:str='hole'):
    """SimSiam embeddings of the grid's targets, L2-normalised (rows dot = cosine similarity), as
    (version, pk -> row, float32 array), or None if the grid has none. Cached until the file changes;
    version identifies the file so row numbers sent by a page can be checked against it."""
    file = grid.directory / f'sim_siam_embeddings_{mag_level}.parquet.zip'
    if not file.is_file():
        return None
    version = f'{file.stat().st_mtime_ns}'
    key = (str(file), version)
    if key not in _embeddings_cache:
        import numpy as np
        import pandas as pd
        df = pd.read_parquet(file, columns=['embeddings'])
        array = np.array(df['embeddings'].to_list(), dtype=np.float32)
        norms = np.linalg.norm(array, axis=1, keepdims=True)
        array /= np.where(norms > 0, norms, 1)
        _embeddings_cache.clear()  # one grid at a time: a 14k x 2048 grid is ~115 MB
        _embeddings_cache[key] = (version, {pk: i for i, pk in enumerate(df.index)}, array)
    return _embeddings_cache[key]


def reference_group(curation:Optional[str], rejected:bool) -> Optional[str]:
    """Reference set of a target for the proximity score: 'good' (curated good), 'bad' (curated bad or
    rejected), or None (to be scored)."""
    if curation == 'good':
        return 'good'
    if curation == 'bad' or rejected:
        return 'bad'
    return None


def nearest_cosine_distance(embeddings, query_rows, ref_rows, chunk=2048):
    """Cosine distance from each query row to its nearest reference row."""
    import numpy as np
    refs = embeddings[ref_rows].T
    nearest = np.empty(len(query_rows), dtype=np.float32)
    for start in range(0, len(query_rows), chunk):
        nearest[start:start + chunk] = (embeddings[query_rows[start:start + chunk]] @ refs).max(axis=1)
    return np.clip(1 - nearest, 0, None)


def proximity_scores(embeddings, query_rows, good_rows, bad_rows) -> List[Optional[float]]:
    """d_bad / (d_good + d_bad) for each query row, with d the cosine distance to the nearest good / bad
    row in the full embedding: 1 on a good one, 0 on a bad one. All None if either set is empty."""
    import numpy as np
    if len(good_rows) == 0 or len(bad_rows) == 0:
        return [None] * len(query_rows)
    query_rows = np.asarray(query_rows, dtype=int)
    d_good = nearest_cosine_distance(embeddings, query_rows, np.asarray(good_rows, dtype=int))
    d_bad = nearest_cosine_distance(embeddings, query_rows, np.asarray(bad_rows, dtype=int))
    total = d_good + d_bad
    scores = np.divide(d_bad, total, out=np.full_like(total, 0.5), where=total > 0)
    return [round(float(v), 4) for v in scores]


def embedding_proximity(grid:AutoloaderGrid, pks:List[str], mag_level:str, reference:List[Optional[str]]):
    """Proximity score on the full embedding (proximity_scores) of each target whose reference is None,
    against the targets marked 'good' / 'bad'. Returns (version, embedding row per target (-1 if none),
    score per target (None for the references and targets with no embedding)); version is None if the
    grid has no embeddings."""
    loaded = normalized_embeddings(grid, mag_level)
    if loaded is None:
        return None, [-1] * len(pks), [None] * len(pks)
    version, row_of, embeddings = loaded
    rows = [row_of.get(pk, -1) for pk in pks]
    query = [j for j, r in enumerate(rows) if r >= 0 and reference[j] is None]
    scores = [None] * len(pks)
    values = proximity_scores(embeddings, [rows[j] for j in query],
                              [r for r, g in zip(rows, reference) if r >= 0 and g == 'good'],
                              [r for r, g in zip(rows, reference) if r >= 0 and g == 'bad'])
    for j, score in zip(query, values):
        scores[j] = score
    return version, rows, scores


def umap_scores(request, grid_id, maglevel='square'):
    """Proximity scores on the full embedding for the UMAP page, recomputed after a rating.
    POST JSON {version, query, good, bad}: embedding rows (from the page). Returns {scores} aligned with
    query, or 409 if the embeddings changed since the page was loaded."""
    import json
    from django.http import JsonResponse
    if request.method != 'POST':
        return HttpResponse('Method not allowed', status=405)
    mag_level = 'square' if parse_maglevel(maglevel) is AtlasModel else 'hole'
    loaded = normalized_embeddings(AutoloaderGrid.objects.get(grid_id=grid_id), mag_level)
    data = json.loads(request.body)
    if loaded is None or data.get('version') != loaded[0]:
        return JsonResponse({'error': 'The embeddings changed: reload the UMAP.'}, status=409)
    _, _, embeddings = loaded
    rows = [data.get(k, []) for k in ('query', 'good', 'bad')]
    if any(not all(isinstance(r, int) and 0 <= r < len(embeddings) for r in part) for part in rows):
        return JsonResponse({'error': 'Invalid rows.'}, status=400)
    return JsonResponse({'scores': proximity_scores(embeddings, *rows)})


def umap_view(request, grid_id, maglevel='square'):
    """The targets of a map on the SimSiam UMAP (last clustering), with the curated targets and the ones
    the selection rejects highlighted. maglevel is the map's level, as for selector_view:
    'square' shows its holes, 'atlas' its squares. A completed hole opens its high-mag card, to curate it."""
    maglevel_name, maglevel = maglevel, parse_maglevel(maglevel)
    mag_level, target_name = ('square', 'squares') if maglevel is AtlasModel else ('hole', 'holes')
    grid = AutoloaderGrid.objects.get(grid_id=grid_id)
    targets = load_targets_with_labels(maglevel.target_model(), grid_id)
    pks = [t.pk for t in targets]
    x, y = umap_coordinates(grid, pks, mag_level)
    on_map = [i for i, v in enumerate(x) if v is not None]
    context = dict(grid_id=grid_id, maglevel=maglevel_name, target_name=target_name)
    if not on_map:
        context['reason'] = f'No SimSiam UMAP for this grid yet: it needs a SimSiam clustering run on the {target_name}.'
        return TemplateResponse(request, 'umap_view.html', context)
    rejected = rejected_by_other_filters(grid, targets, '', maglevel)  # nothing excluded: the full selection
    curated = target_curation(grid, targets, maglevel)
    shots = completed_highmags(grid) if mag_level == 'hole' else {}
    # Proximity scores on the full embedding, for the targets that are neither curated nor rejected.
    emb_version, emb_rows, emb_scores = embedding_proximity(
        grid, [pks[i] for i in on_map], mag_level, [reference_group(curated[i], rejected[i]) for i in on_map])
    curation_method = CURATION_LABEL_METHODS[0]
    points = dict(
        pk=[pks[i] for i in on_map],
        x=[x[i] for i in on_map],
        y=[y[i] for i in on_map],
        rejected=[bool(rejected[i]) for i in on_map],
        curated=[curated[i] for i in on_map],
        completed=[targets[i].status == status.COMPLETED for i in on_map],
        shots=[shots.get(pks[i], []) for i in on_map],
        emb_row=emb_rows,
        emb_score=emb_scores,
    )
    context.update(
        graph=plot_umap(),
        points=points,
        groups=[dict(key=key, name=name) for key, name, _ in UMAP_GROUPS],
        curation_method=curation_method,
        curation_classes=curation_classes(curation_method),
        clickable=mag_level == 'hole',
        emb_version=emb_version,
        n_holes=len(pks),
        n_off_map=len(pks) - len(on_map),
    )
    return TemplateResponse(request, 'umap_view.html', context)


_PLOTLY_JS = None

def plotly_js(request, version):
    """The plotly.js bundle that ships with the installed plotly.py, served once and cached by the
    browser (the version is in the URL, so an upgrade changes the URL). Pages load it from base.html,
    so plot fragments don't have to inline the 4.8 MB library each time."""
    global _PLOTLY_JS
    if version != get_plotlyjs_version():
        return HttpResponse('Unknown plotly.js version', status=404)
    if _PLOTLY_JS is None:
        _PLOTLY_JS = get_plotlyjs()
    response = HttpResponse(_PLOTLY_JS, content_type='application/javascript')
    response['Cache-Control'] = 'public, max-age=31536000, immutable'
    return response


def extract_selector_limits(data:HttpRequest):
    kwargs = dict()
    low_limit = data.get('low_limit', None)
    high_limit = data.get('high_limit', None)
    apply_to = data.get('apply_to', 'grid')
    if apply_to == 'grid_type':
        kwargs = {'save_to':save_to_grid_type}
    return low_limit, high_limit, kwargs

def save_selector_limits(request:HttpRequest, grid_id, selector):
    logger.debug(f'Request received: {request.__dict__}')
    if request.method != 'POST':
        return HttpResponse('Method not allowed', status=405)
    low_limit, high_limit, kwargs = extract_selector_limits(request.POST)
    if high_limit is None:
        return HttpResponse('High Limit cannot be none', status=400)
    save_selector_data(grid_id=grid_id,selector_name=selector, data=dict(low_limit=low_limit, high_limit=high_limit), **kwargs)
    return TemplateResponse(request, 'update_all_button.html', {'grid_id': grid_id}, status=200)


@api_view(['POST'])
def save_selector_limits_json(request, grid_id, selector):
    logger.debug(f'Request received: {request.__dict__}')
    if request.method != 'POST':
        return Response({'error':'Method not allowed'}, status=405)
    low_limit, high_limit, kwargs = extract_selector_limits(request.data)
    if high_limit is None:
        return Response({'error': 'High Limit cannot be none'}, status=400)
    save_selector_data(grid_id=grid_id,selector_name=selector, data=dict(low_limit=low_limit, high_limit=high_limit), **kwargs)
    return Response({'success': True}, status=200)

@api_view(['GET'])
def get_selector_limits(request, grid_id, selector, maglevel='square'):
    logger.debug(f'Request received: {request.__dict__}')
    maglevel = parse_maglevel(maglevel)
    if maglevel is None:
        return Response({'error': "Invalid maglevel. Should be 'atlas' or 'square'. "}, status=400)
    grid_id = AutoloaderGrid.objects.get(grid_id=grid_id)
    selector_sorter = initialize_selector(grid_id, selector, queryset=maglevel.target_model().display.filter(grid_id=grid_id))

    return Response({'low_limit': selector_sorter.limits[0], 'high_limit': selector_sorter.limits[1]}, status=200)

# class CollectionStatsView(TemplateView):
#     template_name = "autoscreenViewer/collection_stats.html"

#     def ctfGraph(self,grid_id):
#         ### NEED TO MOVE THE GRAPHING LOGIC OUTSIDE OF HERE
#         all_data = list(HighMagModel.objects.filter(status='completed', grid_id=grid_id).order_by('completion_time').values_list('ctffit', flat=True)) # replace with your own data source
#         all_data = list(map(lambda x: 15 if x > 15 else x, all_data))
#         latest_data = all_data[-100:]
#         hist_all = go.Histogram(x=all_data, nbinsx=30, name='All')
#         hist_latest = go.Histogram(x=latest_data, nbinsx=30, name='Latest 100')


#         layout = go.Layout(
#                             title='CTF fit distribution',
#                             xaxis=dict(
#                                 title='CTF fit resolution (Angstrom)',
#                             ),
#                             yaxis=dict(
#                                 title='Number of exposures'
#                             ),
#                             showlegend=True,
#                         )
#         fig = go.Figure(data=[hist_all,hist_latest],layout=layout,)

        
#         graph = fig.to_html(full_html=False)
#         return graph
    
#     def ice_thickness_graph(self,grid_id):
#         ### NEED TO MOVE THE GRAPHING LOGIC OUTSIDE OF HERE
#         all_data = list(HighMagModel.objects.filter(status='completed', grid_id=grid_id, ice_thickness__isnull=False).order_by('completion_time').values_list('ice_thickness', flat=True)) # replace with your own data source
#         # all_data = list(map(lambda x: 15 if x > 15 else x, all_data))
#         latest_data = all_data[-100:]
#         hist_all = go.Histogram(x=all_data, nbinsx=30, name='All')
#         hist_latest = go.Histogram(x=latest_data, nbinsx=30, name='Latest 100')


#         layout = go.Layout(
#                             title='Ice thickness distribution',
#                             xaxis=dict(
#                                 title='Esstimated ice thickness (nm)',
#                             ),
#                             yaxis=dict(
#                                 title='Number of exposures'
#                             ),
#                             showlegend=True,
#                         )
#         fig = go.Figure(data=[hist_all,hist_latest],layout=layout,)

        
#         graph = fig.to_html(full_html=False)
#         return graph

#     def get_context_data(self, grid_id, **kwargs):
#         context = super().get_context_data(**kwargs)
#         grid= AutoloaderGrid.objects.get(pk=grid_id)
#         context.update(get_hole_count(grid))
#         context['graph'] = self.ctfGraph(grid_id)
#         context['ice_thickness_graph'] = self.ice_thickness_graph(grid_id)
#         return context
    
#     def get(self,request, grid_id, *args, **kwargs):
#         context = self.get_context_data(grid_id, **kwargs)
#         return render(request,self.template_name, context)
    
# def getUsersInGroup(request):
#     group = request.GET.get('group',None)
#     if group is None:
#         return HttpResponse('Group not specified')
#     users = User.objects.filter(groups__name=group)
#     options = [{"value":u.username,"field":u.username} for u in users] 

#     return render(request, "general/options_fields.html", {"options": options})

# def getMicroscopeDetectors(request):
#     microscope = request.GET.get('microscope_id',None)
#     if microscope is None:
#         return HttpResponse('Microscope not specified')
#     detectors = Detector.objects.filter(microscope_id=microscope)
#     options = [{"value":d.pk,"field":d} for d in detectors]
#     return render(request, "general/options_fields.html", {"options": options})