
from typing import List, Optional
import logging
import random
from functools import partial
from Smartscope.lib.image.target import Target
from Smartscope.core.models import AtlasModel
from smartscope_connector.Datatypes.querylist import QueryList
from Smartscope.core.selector_sorter import initialize_selector, initialize_selector_from_embeddings
from Smartscope.core.settings.worker import PLUGINS_FACTORY, CURATION_LABEL_METHODS
import numpy as np

from smartscope_connector import models

logger = logging.getLogger(__name__)

def create_target(target:models.target.Target, model:models.target.Target, finder:str, classifier:Optional[str]=None, start_number:int=0, **extra_fields):
    target_dict = target.to_dict()
    context = dict(number=start_number)
    context['finders'] = [models.target_label.Finder.model_validate(target_dict | dict(method_name=finder))]
    if classifier is not None:
        context['classifiers'] = [models.target_label.Classifier(method_name=classifier,label=target.quality)]
    data = target_dict | context | extra_fields
    obj = model.model_validate(data)
    return obj

def add_targets(targets:List[Target], model:Target, finder:str, classifier:Optional[str]=None, start_number:int=0, **extra_fields):
    output = []
    for ind, target in enumerate(targets):
        number = ind + start_number
        output.append(create_target(target, model, finder, classifier, number, **extra_fields))
    return QueryList(output)


def get_target_methods(targets, method_type:['selectors','finders','classifiers']='selectors'):
    def get_selector_methods_names(target):
        items = getattr(target, method_type)
        if isinstance(items, list):
            return map(lambda x: x.method_name, items)
        return map(lambda x: x.method_name ,list(items.all()))

    return set().union(*map(get_selector_methods_names, targets))


TARGET_LABEL_RELATIONS = ('finders', 'classifiers', 'selectors')

def load_targets_with_labels(model, grid_id) -> list:
    """All targets of `model` (e.g. HoleModel, SquareModel) on a grid, with their finders, classifiers
    and selectors preloaded, for whole-grid passes like filter_targets.

    Same result as prefetch_related on those generic relations, but much faster on large grids
    (~1.5 s instead of ~9 s for 14k holes): Django's generic prefetch builds a queryset per target,
    here each relation is one query grouped in Python. `.all()` on a relation then returns the
    preloaded list without querying."""
    from collections import defaultdict
    from django.contrib.contenttypes.models import ContentType
    from Smartscope.core.models import Finder, Classifier, Selector

    targets = list(model._base_manager.filter(grid_id=grid_id))
    content_type = ContentType.objects.get_for_model(model)
    pks = [t.pk for t in targets]
    for name, label_model in zip(TARGET_LABEL_RELATIONS, (Finder, Classifier, Selector)):
        grouped = defaultdict(list)
        for label in label_model.objects.filter(content_type=content_type, object_id__in=pks):
            grouped[label.object_id].append(label)
        for target in targets:
            if not hasattr(target, '_prefetched_objects_cache'):
                target._prefetched_objects_cache = {}
            target._prefetched_objects_cache[name] = grouped.get(target.pk, [])
    return targets


def randomized_choice(filtered_set: set, n: int):
    choices = []
    while n >= len(filtered_set):
        choices += list(filtered_set)
        n -= len(filtered_set)
        logger.debug(f'More choices than length of filtered set, choosing one of each {choices}. {n} left to randomly choose from.')
    for i in range(n):
        choice = random.choice(list(filtered_set))
        logger.debug(f'For {i}th choice, choosing {choice} from {filtered_set}.')
        choices.append(choice)
        filtered_set.remove(choice)
    return choices

def choose_get_index(lst, value):
    indices = [i for i, x in enumerate(lst) if x == value]
    if indices == []:
        return None
    choice = random.choice(indices)
    return choice


def filter_out_of_range(target,stage_radius_limit:int = 975, offset_x:float=0, offset_y:float=0):
    return str(int(target.is_position_within_stage_limits(stage_radius_limit, offset_x, offset_y))) + "_"

def count_filtered(filtered, value:str="0"):
    return len(list(filter(lambda x: x == value, filtered)))

def curation_labels(grid, level:str='hole') -> dict:
    """Curation labels of this grid rolled up per hole (level='hole') or per square (level='square'):
    {pk: 1 if any curation label on it (or on its high-mag images) is good, else 0}. Uncurated ones are absent.
    A label is good when its class 'value' in the plugin config is > 0 and bad when <= 0, as in filter_targets."""
    from Smartscope.core.models import HoleModel, HighMagModel
    if level not in ('hole', 'square'):
        raise ValueError(f"level should be 'hole' or 'square', got {level!r}")
    hole_key, highmag_key = ('hole_id', 'hole_id') if level == 'hole' else ('square_id', 'hole_id__square_id')
    fields = ('classifiers__method_name', 'classifiers__label')
    rows = list(HoleModel.objects.filter(grid_id=grid, classifiers__method_name__in=CURATION_LABEL_METHODS)
                .values_list(hole_key, *fields))
    rows += list(HighMagModel.objects.filter(grid_id=grid, classifiers__method_name__in=CURATION_LABEL_METHODS)
                 .values_list(highmag_key, *fields))
    labels = {}
    for key, method, label in rows:
        classes = PLUGINS_FACTORY.get_plugin(method).classes
        if label not in classes:
            logger.warning(f'Unknown label {label!r} for classifier {method!r}; ignoring it.')
            continue
        good = int(classes[label].value > 0)
        labels[key] = max(labels.get(key, 0), good)
    return labels

def add_selector_to_score_string(score, selector_class):
    return score + str(selector_class)

def filter_targets(grid, targets, stage_radius_limit:int = 975, offset_x:float=0, offset_y:float=0, exclude_selectors=()):
    classifiers = get_target_methods(targets, 'classifiers')
    selectors = get_target_methods(targets, 'selectors') - set(exclude_selectors)
    emdbedding_methods = ['Sim Siam Clustering']

    ##Filter out of range targets
    filter_oor_partial = partial(filter_out_of_range, stage_radius_limit=stage_radius_limit, offset_x=offset_x, offset_y=offset_y)
    filtered = list(map(filter_oor_partial, targets))
    logger.debug(f'Number of targers: {len(filtered)}. Number of targets out of range: {count_filtered(filtered)}')
    # for classifier in classifiers:
    for ind, target in enumerate(targets):
        # if '0' in filtered[ind]:
        #     continue
        t_classifiers = target.classifiers
        if not isinstance(t_classifiers, list):
            t_classifiers = list(t_classifiers.all())
        for classifier in classifiers:
            label = next(filter(lambda x: x.method_name == classifier, t_classifiers),None)
            if label is None:
                continue
            value = PLUGINS_FACTORY.get_plugin(classifier).classes[label.label].value
            if value <= 0:
                filtered[ind] += '0'
            else:
                filtered[ind] += str(value)
        filtered[ind] += "_"
    logger.debug(f'Filtered classes against classifiers {classifiers}: {filtered}')            
    # filtered = np.array(filtered)
    for selector in selectors:
        sorter = initialize_selector(grid, selector, targets)
        filtered = list(map(add_selector_to_score_string, filtered, sorter.classes))

    filtered = list(map(lambda x: x + "_", filtered))
    
    for plugin in emdbedding_methods:
        sorter = initialize_selector_from_embeddings(grid, plugin, targets)
        if sorter is None:
            logger.warning(f'No selector found for {plugin} in grid {grid.grid_id}. Skipping.')
            continue
        filtered = list(map(add_selector_to_score_string, filtered, sorter.classes))
    
    
    logger.debug(f'Filtered classes against classifiers {classifiers} and selectors {selectors}: {filtered}')
    
    return filtered

def apply_filter(targets, filtered, invert= False):
    if invert:
        return [target for target, filt in zip(targets, filtered) if '0' in filt]
    return [target for target, filt in zip(targets, filtered) if '0' not in filt]

def prepare_filtered_set(filters)-> set:
    filtered_set = set(filters)
    return {s for s in filtered_set if '0' not in s}


def select_random_areas(targets, filtered, n, output=None):
    filtered_set = prepare_filtered_set(filtered)
    if len(filtered_set) == 0:
        return filtered_set if output is None else output
    output = [] if output is None else output
    logger.debug(f'Selecting from {len(filtered_set)} subsets.')
    choices = randomized_choice(filtered_set, n)
    logger.debug(f'Randomized choices: {choices}')
    for choice in choices:
        assert len(targets) == len(filtered), f'Length of targets {len(targets)} and filtered {len(filtered)} do not match.'
        ind = choose_get_index(filtered, choice)
        if ind is None:
            break
        selection = targets[ind]
        assert '0' not in filtered[ind], f'Filtered value {filtered[ind]} for target {selection} is not valid.'
        del filtered[ind]
        del targets[ind]
        output.append(selection)
    if len(output) < n:
        logger.debug(f'Not enough valid targets from {filtered_set}, {len(output)} selected, {n} required. Selecting more.')
        n = n - len(output)
        return select_random_areas(targets, filtered, n, output)
    return output

def prune_targets(targets, filtered, **extra_filters):
    def filter_func(target, filt):
        for key, value in extra_filters.items():
            if getattr(target, key) != value:
                return '_0'
        return '_1'

    for ind, target in enumerate(targets):
        filtered[ind] += filter_func(target, filtered[ind])
    return targets, filtered

def select_n_areas(parent, n, is_bis=False):
    if n == 0:
        return []
    additional_filters = dict()
    if is_bis:
        additional_filters['bis_type'] = 'center'

    limits_kwargs = {}
    if isinstance(parent, AtlasModel):
        detector = parent.grid_id.session_id.detector_id
        limits_kwargs['offset_x'] = detector.atlas_to_search_offset_x
        limits_kwargs['offset_y'] = detector.atlas_to_search_offset_y

    additional_filters['status'] = None
    targets = list(parent.targets.all())
    if len(targets) == 0:
        return []
    filtered= filter_targets(parent.grid_id, targets, **limits_kwargs)
    targets,filtered = prune_targets(targets, filtered, **additional_filters)
    logger.debug(f'Filtered targets: {len(filtered)}, {filtered}')
    assert len(targets) == len(filtered), f'Length of targets {len(targets)} and filtered {len(filtered)} do not match.'
    if n < 0:
        return apply_filter(targets, filtered)
    return select_random_areas(targets, filtered, n)

def set_or_update_refined_finder(instance, stage_x, stage_y, stage_z):
    refined = next(filter(lambda x: x.method_name == 'Recentering',instance.finders), None)
    if refined is None:
        original_finder = instance.finders[0]
        refined = models.target_label.Finder(method_name='Recentering',
                                x= original_finder.x,
                                y= original_finder.y,
                                stage_x=stage_x,
                                stage_y=stage_y,
                                stage_z=stage_z,)
        instance.finders.insert(0,refined)
        return instance
    index = instance.finders.index(refined)
    instance.finders[index].set_stage_position(x=stage_x, y=stage_y, z=stage_z)
    return instance
