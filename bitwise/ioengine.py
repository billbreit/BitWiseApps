"""
module:     ioengine
version:    v0.0.3
sourcecode: https://github.com/billbreit/BitWiseApps
copyleft:   2025 by Bill Breitmayer
licence:    GNU GPL v3 or above
author:     Bill Breitmayer

IOEngine is a prototype of a process engine (driver) for an IOMap.

IOEngine is a state-transition engine (driver) for the actions defined in
an IOMap.  IOEngine drives an IOMap, like a multi-step process engine.

The basic flow is from a values dictionary binding to evaluaions of conditions
using the values to actions using the conditions as triggers to perform the
action.

Keys ( event is values_changed > 0 in values dict )
   - used in ->  Conditions
       - used in ->  Action Triggers

Forward mapping also allows for backward mapping, such as when testing/binding
changed conditions to their their changed values.

Keys ( in values dict )
   - use <-  Conditions
        - use <-  Action Triggers

The cross-references for forward/backward mapping between
Keys-Conditions-Actions ( 'xrefs' ) can consume a significant amount
of memory on small platforms.

There are two distinct types of logic engine:

Transactor engine that retests all actions and conditions every cycle

Monitor engine that only retests actions where either:
- changed values change conditions in actions triggers 
- actions that are running and no trigger conditions have changed from
  true to false, in other words, continuing actions from the last cycle.

"""

# Important: The demo is set up in 'visible engine' mode generating a
# massive amount of output. Set terminal scrollback to 1000 to play it safe,
# maybe 2000 for the fan_engine demo. 'clear' on Linux, 'cls' on Windows.

# from collections import OrderedDict as odict # may need for mpy
from collections import namedtuple

from iomapper import IOMapper, Map, MM, SetVal, Run
import iomapper

from jfloader import JSONFileLoader

from lib.core.utils import is_micropython
from lib.core.gentools import chain
from lib.core.bitops import power2, bit_indexes, diff, diffTrue, \
                            diffFalse, all_of, none_of, bitslice_set

from lib.evaluator import Evaluator, Condition

from lib.vdict import VolatileDict, checkstats

# EDEBUG = True      # both code debugging and action/condition debugging
EDEBUG = False   # both code debugging and action/condition debugging



class IOEngineFactory(object):
    """Engine customizations based on use-case senarios:
        1 - monitor type, fan example, run() loop
        2 - transactional type, may not be appropriate at io level.  might boil
            down to populated static values dict with a few volatile items,
             ex. 'customer' and 'customer order' from iomapper.
        3 - messaging type, TBD. There might be IO queues driving it.
        4 - constraint type, where the XORs live.

        Needs to be some sort of 'routine' conflict detection and
        exception handling/logging capability as build parameters.

        The IO Engine factory may be invoked by a 'Process Engine'.  The
        Process Engine might be mediating/juggling between different ioengines.

     """
    pass


""" ### IOEngineDef ###

    iomapper:IOMapper or subclass
    evaluator: Evaluator or subclass
    conditions: dict[ str, list[list[Condition]]
       action key, outer list is multiple OR triggers, inner is AND conditions
    readkeys: list[str] - to override readkeys in IOMapper.
    cmacros: dict[str,list[Condition] - a condition macro replaces itself with
                                        a set of repetitive conditions.
    conflict_sets: list[str|set[str]] - string mean 'conflict key', gets
                                        expanded into set[action keys]
    from_dict :dict - a IOEngine instances defined in a dictionary, possibly
                      restored from a json file. opposite of to_dict.
    debugging; boolean - for debugging rulebase, not yet used,

"""

# no namedtuple._fields in mpy
ioenames = ['iomapper',
            'evaluator',
            'conditions',
            'readkeys',
            'cmacros',
            'conflict_sets',
            'from_dict',
            'debugging']

IOEngineDef = namedtuple('IOEngineDef', ioenames)

# Action Def for:
#  name: str - action key, default Run('action') unless overriden in script.
#  conditions / trigger conditions: list[Cond]|list[list[Cond]]
#  script:list[SetVal|Run] -  list of script command, overrides Run('action').
#  Not implemeted yet.

ActionDef = namedtuple('ActionDef', ['name', 'conditions', 'script'])

# CMacro - name for repeating set of conditions.  Lookup name in cmarcos dict
# and expand into lists of conditions that get built into action_trigger_xref.
# __init__ param self.cmacros: dict[str, list[Condition]]

CMacro = namedtuple('CMacro', ['name'])  # used in list of conditions.


class IOEngineError(Exception):
    pass


class IOEngineBase():
    """ Keys in the values dict
          - used in ->  Conditions
                - used in -> Action Triggers.
    The 'event' is a changed value in the values dict.

    Both forward mapping and back mapping are both useful.

    Prototype - may need refactoring, more like a factory, where ECA is an
       IOEngineDef. Can this even be subclassed, more like sequence of
       function wrappers ?, will need many more parameters for handling
       customizations from ioengine factory.

    ### Engine Definition, External Structre

       mapper: IOMapper  - mapping external functions calls,
                           either afferent or efferent.

       mapper has mapper.values:  VolitaleDict - source of all values for
                                  IOEngine and mapper.

       evaluator: Evaluator - evaluates condition and returns T/F
 -
       conditions: dict[str,list[list[Condition]]]
          action keys with list of ORs with embedded ists of AND conditions

       read_keys: list[str] - list of action keys in IOMapper for
          read_into_values, can read a subset of source values into the
          values dict rather than using the default read_keys defined in
          the IOMapper.  Could also be a 'side process' for minor binding
          cycles between major cycles.

       cond_macros:dict[str,list] - macros for sets of conditions for
         replacement / insetion into action triggers at *build time*.

            Example: CMacro('name') ->{'name': [Condition*('a', 'eq', 'b'),
                                                Condition*('b', 'eq', 'c')],
                                       etc....
                                      }

        conflict_sets: list[str|set[str]] - sets of conflicting action.
               Can use string as 'conflict key'', generating a set of actions
               using the value key.
               ex. conflict key 'device_state' -> { 'device_on', 'device_off' }

        from_dict: dict - create an engine from a dictionary create with the
              to_dict method, possibly saved and restored from a JSON file
              via RuleSetLoader.

        debugging: bool - tool to debug ruleset definition.
            Not yet implemented.


    ### Internal Structures - created at built time __init__

        key_used: int -  a bit mask of keys used in condtions, mapped to
                         vdict.vkeys. Gets AND'ed with vdict.changed, that is,
                         keys changed and keys_used.

        cond_evals: int - representing the evaluated state of the condition set
                     ( and FAPP, the state of the system ).
                     ex. 1110111011  - mapped to -> cond_set

        cond_keys: list - simple list of all occurances keys in the values dict
                          used in a condition.

        condition_set: list[Condition] - calling this a set, but it is a
                    sorted list of unique conditions in an indexable list form.

        # Action <-> Conditions

        action_trigger_xref: list[tuple] - indexed to cond_set.
             ex. [('action', 0b00101), etc.].

             An action, trigger pair will appear for each OR construction
             defined in the action:conditions dictionary.

        cond_trigger_xref: list[int] - mapping to -> action_triggers,
          detect potentially changed triggers to test, if match, add action
          to agenda.

        # Key <-> Conditions

        key_conds_xref: dict[str, int] - action, integer index to key usage in
            cond_set.  Mainly for detecting conflicts in relations using 'eq',
            ex. device  can not be both ON and OFF.
            It represents XOR relational 'meta-rules' about condition/rule
            conflicts. There can be strategies for resolution of conflicts,
            ex. simple order of preference in a list, e.g. prefer ON to OFF.

        cond_keys_xref: list[int] - condition set slot --> values dict vkeys.
            Only two references unless rhs is Python type, then only 1 bit set.
            Inverse of key_conds_xref.

            Can be used to identify conflict sets for 'conflict keys',
            like 'device_state' or 'customer_order.status'.

            In practice, action conflicts should be eliminated with
            filtering conditions.

        See https://en.wikipedia.org/wiki/Rule-based_system
    """

    _export_attrs = ['mapper', 'evaluator', 'conditions', 'read_keys',
                     'cond_macros', 'conflict_sets', 'condition_set',
                     'action_trigger_xref', 'cond_actions_xref',
                     'key_conds_xref', 'cond_keys_xref', 'keys_used']

    def __init__(self,
                 mapper: IOMapper = None,
                 evaluator: Evaluator = None,
                 conditions: dict = None,
                 readkeys: list = None,
                 cmacros: dict = None,     # use kws
                 conflict_sets: list = None,  # list[str|set[str]]
                 from_dict: dict = None,
                 debugging: bool = False):

        if EDEBUG:
            print('### Entering IOEngine __init__ ###')
            print()

            '''  if needed
            print('### IOMapper ')
            print()
            print('IOMapper.iomap: ')
            for k, v in mapper.iomap.items():
                print(f"{k:16}:  {v}")
                # print(f"  {v}")
            print()
            '''

            print('Initial Values Dict: ')
            print(mapper.values)
            print()
            print('local vals: ', mapper.local_vals)
            print()
            print('transforms:  ', mapper.transforms)
            print()

        if mapper.values is not None and isinstance(mapper.values,
                                                    VolatileDict):
            self.values = mapper.values
        else:
            raise IOEngineError(
                 'Values Dict Empty: must provide VolatileDict with values.')

        self.evaluator = evaluator or Evaluator()  # if None, default
        self.last_known_cond_evals: int = 0         # may be useful

        # Test for from_dict, then do reload using from_dict

        if from_dict:
            if EDEBUG:
                print('--> Initializing with ruleset dict.')
                # print('from dict ')
                # print(from_dict)
                print()
            self.load_from_dict(from_dict)
            if mapper:
                if EDEBUG:
                    print('--> Override mapper instance with ', mapper)
                    print()
                self.mapper = mapper  # if mapper inst, override
            self.cond_evals = 0
            self.values.reset()
            if EDEBUG:
                print('--> IOEngine built from dictionary. ')
                print()
                # self.engine_info()
                print()
                print('### Exiting IOEngine __init__ ### \n')
                print()
            return

        self.mapper: IOMapper = mapper  # usually subclass

        # 'cycle driver' keys, action keys for the next read cycle,
        # more efficient than initalizier 'all vreturns' in iomapper.
        # Some action keys in the list may change or trigger objects
        # and not have vreturns.

        self.read_keys = readkeys or self.mapper.read_keys
        self.cond_macros = cmacros or {}

        # expand CMacro[name], rebuild conditions by key
        # dectect, lookup cmacros:dict[str, list[Conditions]]
        # if CMacro for condition, append

        # conditions:dict[str,list[list[Condition]]]

        for k, conds in conditions.items():
            if not isinstance(conds[0], list):  # list -> list[list]
                conditions[k] = [conds]

        # dict[str,list[list[Condition]]]
        self.conditions: dict = self._expand_cmacros(conditions or {})

        # ### Start building internal structures ###
        # Need to figure out dependencies between methods

        # condition_set, sorted list of unique conditions,
        # list of Condition( lhs, rel, rhs ) namedtuples.
        # Most xref structures map either to or from the unique
        # slot index of the Condition in the condition_set.

        self.condition_set: list[Condition] = self._build_cond_set()

        # ## Build Cross References ( xrefs )
        # ## Most xref internal structures will be built in an IOEngine
        # ## subclass.  Shown below for copy-down to subcalss __init__.

        # action-to-cond( 'triggers' int form ) xref,
        # when trigger int matches ( subset of ) current eval, do action

        self.action_trigger_xref: list[str, int] = \
            self._build_action_trigger_xref()

        # self.cond_actions_xref: list[int] = \
        #     self._build_cond_actions_xref()

        # simple list of all occurances of keys used in in the values
        # dict also # used in conditions.
        #  list[ ('value key', condition_slot:int), temporary

        # self.cond_keys: list[tuple] = self._build_cond_keys()

        # key_used - maps to vdict keys, used to AND with values_changed
        # self.keys_used:int = self._build_keys_used()

        # key-to-condition xref,
        # self.key_conds_xref: dict[str.int] = \
        #     self._build_key_conds_xref()

        # condition-to-keys xref, Not used yet
        # self.cond_keys_xref:list = self._build_cond_keys_xref()

        self.conflict_sets = conflict_sets or []

        if self.conflict_sets:
            self.conflict_sets = self._build_conflict_sets()

        if EDEBUG:
            print('conflict_sets:  ( sets of conflicting actions )')
            for conf in self.conflict_sets:
                print(conf)
            if not self.conflict_sets:
                print([])
            print()

        # cond_evals represents the effective state of the engine,
        # changes can trigger actions
        self.cond_evals = 0  # eval true/false of conditions for values

        if EDEBUG:
            print('Reset initializations in values dict \n')

        self.values.reset()
        if EDEBUG:
            print('## Detailed Engine Info ## \n')
            print('IOEngine type: ', type(self))
            print()
            print('IOEngine Dir: ', dir(self))
            print()
            # print(self.engine_info())
            print()
            print('### Exiting IOEngine __init__ ### \n')
            print()

    def load_from_dict(self,
                       ioe_dict: dict,
                       iomapper=None,
                       evaluator=None):
        """Load  a new instance or reload an existing instance
           using same or new iomapper and evaluator."""

        for attr in self._export_attrs:
            if attr == 'mapper':
                setattr(self, 'mapper',
                        iomapper or ioe_dict['mapper'])
            elif attr == 'evaluator':
                setattr(self, 'evaluator',
                        evaluator or ioe_dict['evaluator'])
            else:
                setattr(self, attr, ioe_dict[attr])

    def to_dict(self) -> dict:
        """Emit a dictionary of IOEngine basic defs and built internal
           structures.  Building the four xrefs and other internals
           causes visible ( 2 sec ! ) delay on a RP Rico.  Can speed
           up __init__ with from_dict parameter, used with IOMapper and
           Evaluator params for new instance."""

        ioe_dict = {}

        for attr in self._export_attrs:
            ioe_dict[attr] = getattr(self, attr)

        return ioe_dict

    # ### Private Build Methods for __init__

    def _expand_cmacros(self, cond_dict: dict[str, list[Condition]]) -> dict:
        """ dict[str,list[Condition|list[Condition]]]"""

        if EDEBUG and self.cond_macros:
            print('Expanding condition macros: ',
                  self.cond_macros.keys())
            print()

        for k, v in cond_dict.items():

            new_conds = []
            for cond in v:
                new_list = []
                for c in cond:
                    if isinstance(c, CMacro):
                        exp_conds = self.cond_macros[c.name]
                        new_list.extend(exp_conds)
                    else:
                        new_list.append(c)
                new_conds.append(new_list)

            cond_dict[k] = new_conds

        return cond_dict

    def _build_cond_keys(self) -> list[tuple]:
        """List of occurances of value dict keys used in conditions,
            [( value_key1, condition1:int ),  slot position
            ( value_key1, condition2:int )]

             Build matches for values changed, re-eval action condition.

         """

        lhs_keys = [(cond.name_lhs, i) for i, cond
                    in enumerate(self.condition_set)]
        rhs_keys = [(cond.name_rhs, i) for i, cond
                    in enumerate(self.condition_set)
                    if isinstance(cond.name_rhs, str)
                    and cond.name_rhs in self.values]

        return list(chain(lhs_keys, rhs_keys))

    def _build_keys_used(self) -> int:
        """A mask for AND with values.changed int.
           Value keys used in conditions --> slot for vkeys in the
           values dict. ANDed with values_changed for 'changed and used'
           filter."""

        cond_keys = self._build_cond_keys()

        value_keys_used = set([key for key, cond in cond_keys])

        key_xref = 0
        for key in value_keys_used:
            key_xref |= 1 << self.values.vkeys.index(key)

        return key_xref

    def _build_cond_set(self) -> list[Condition]:
        """
          The Condition Set: a *list* of unique conditions that are used
          by perhaps several actions in the action:[Conditions] dict.
          Almost all xrefs map either to it or from it. Defines the
          'key' to interpret evaluated conditions in cond_evals:int.

        """

        conds = [cond for condlist in self.conditions.values()
                 for cond in condlist]

        wcond_list: list = []  # working cond_list
        for cond in conds:
            for con in cond:
                wcond_list.append(con)

        # Get rid of duplicated and sort

        return sorted(list(set([cond for cond in wcond_list])))

    # the xref methods need work - they are very slow on a Pico.
    # To reduce build order dependency, some may get run twice.
    # Check attrs first ?

    def _build_action_trigger_xref(self) -> list[tuple]:
        """ Action -> Conditions.  Backward mapping. Inverse of
            Cond -> Actions, that is cond_actions_xref.

            Match trigger against eval conds,
            if match read/write action in iomapper.

            [('action_key1', 0b10101),   # OR
              'action_key1', 0b01010),
             ('action_key2', 0b01101) ]

          When match cond_evals ( 0b101110 & 0b01010 },
          run 'action_key1', slot 1 trigger
         """

        at_xref = []

        for action, conds in self.conditions.items():
            for cond in conds:
                cond_trigger: int = 0
                for con in cond:
                    i = self.condition_set.index(con)
                    cond_trigger |= power2(i)
                at_xref.append((action, cond_trigger))

        return at_xref

    def _build_cond_actions_xref(self) -> list[int]:
        """Condition --> Actions, forward map, inverse of
           action trigger xref. Slot position in list is same as
           position in the cond_set.
           Also used to build conflict set.
           """
        c_a_xref = [0] * len(self.condition_set)
        for i, act_trig in enumerate(self.action_trigger_xref):
            for index in bit_indexes(act_trig[1]):
                c_a_xref[index] |= power2(i)

        return c_a_xref

    def _build_key_conds_xref(self) -> dict[str, int]:
        """Value Key --> Conditions, where used map to cond_set.
           Similar to condition conflict sets. If key used in more than
           one condition, with different values in 'eq' relations,
           then conflict. Both can not both be true at same time."""

        cond_keys = self._build_cond_keys()

        kc_xref = {k: 0 for k, i in cond_keys}
        for k, i in cond_keys:
            kc_xref[k] |= power2(i)

        return kc_xref

    def _build_cond_keys_xref(self) -> list[int]:
        """ Condition slot --> Value Keys, map to values.vkeys.
            Should be two references unless rhs is Python type.
            Inverse of key_conds_xref.  Not used yet."""

        c_k_xref = [0] * len(self.condition_set)
        for k, v in self.key_conds_xref.items():
            for index in bit_indexes(v):
                c_k_xref[index] |= power2(self.values.vkeys.index(k))

        return c_k_xref

    def _build_conflict_sets(self) -> list[set]:
        """ conflict_sets: list[str|set]

            Conflicts between actions. Two types of conflict, conflicts
            between conditions and conflict bewteen actions.

            Conflicts between conditions are nearly impossible based
            on the unique source of values in the values dict. Maybe
            later in other usage scenaios.

            Action conflicts are any two acions that require a state
            change the same underlying object.  A conflict set may be
            either:

            1 - A set of names of actions in action_cond_xref that
               are in conflict.

            2 - A name of a value key in the values dict, a conflict key,
                for a dependency chase for value key:
                conditions -> the action_triggers where used,
                returning a set of action names.

            If current state ( cond_evals ) AND condition conflict sets have
            more than one bit set, then conflict."""

        conflict_list: list[set] = []

        key_conds_xref: dict[str, int] = self._build_key_conds_xref()
        cond_actions_xref = self._build_cond_actions_xref()

        # action conflicts
        for conflict in self.conflict_sets:
            if isinstance(conflict, set):
                conflict_list.append(conflict)
            else:
                action_conflicts = {self.action_trigger_xref[aindex][0]
                    for cindex in bit_indexes(key_conds_xref[conflict])
                    for aindex in bit_indexes(cond_actions_xref[cindex])}

                conflict_list.append(set(action_conflicts))

        return conflict_list

        # potential condition conflicts, to find 'conflict key'
        # conflict_conditions:list[tuple] = [(cond, key) for key, cond in
        # self.key_conds_xref.items()
        #                            if more_than_one_bit_set(cond)]
        # gets all, not just 'eq'

    # ## Public Methods ## #

    def evaluate_cond(self, cond: Condition):
        """Just evaluate a condition, no state change"""

        lhs, rel, rhs = cond
        vlhs = self.values[lhs]
        if isinstance(rhs, str) and rhs in self.values:
            vrhs = self.values[rhs]
        else:
            vrhs = rhs  # treated as python 'atomic'

        return self.evaluator.validate(rel, vlhs, vrhs)  # returns T / F

    def evaluate_all_conds(self):
        """Reset/synchronize local cond_evals to iomapper.values dict"""

        cond_evals = 0

        for i, cond in enumerate(self.condition_set):
            if self.evaluate_cond(cond):
                cond_evals |= power2(i)

        self.cond_evals = cond_evals

    @property
    def agenda(self):

        return self.mapper.agenda

    def add_agenda(self, agenda):
        """Add command ( SetVal or Run ) for next cycle."""

        self.mapper.add_agenda(agenda)

    def run_cycle(self):
        """Run a binding cycle for iomapper.  This is the main entry
           point into IOEngine.  Must be implemented in subclass.
        """
        raise NotImplementedError

    def run(self, limit: int = 0):
        """Perform run_cycle 'limit' number of times"""

        n = 1

        while n <= limit:

            if EDEBUG:
                print('Running cycle: ', n)

            self.run_cycle()

            if EDEBUG:
                print('keys changed: ', self.values.keys_changed())
                print()

            n += 1


class TransactorEngine(IOEngineBase):
    """Transaction Type Event-Condition-Action Engine"""

    # Attrs exported in to_dict method
    _export_attrs = ['mapper', 'evaluator', 'conditions', 'read_keys',
                     'cond_macros', 'conflict_sets', 'condition_set',
                     'key_conds_xref', 'action_trigger_xref']

    def __init__(self, *args, **kwargs):


        super().__init__(*args, **kwargs)

        # action-to-cond(trigger) xref, built by default in IOEBase

        # key-to-condition xref,
        self.key_conds_xref: dict[str, int] = self._build_key_conds_xref()

        if EDEBUG:
            print('Engine Info')
            print(self.engine_info())
            print()

    def _find_actions_to_test(self):
        """Test all actions."""
        
        return range(len(self.action_trigger_xref))

    def run_cycle(self):
        """Run a binding cycle for iomapper.  This is the main entry
           point into IOEngine.

           As set up, it runs in 'montitor mode' first and then in
           'transaction mode'."""

        self.mapper.read_into_values(self.read_keys)   # state changing

        if EDEBUG:
            print()
            print('Updated value dict: ', self.values)
            print()

        if EDEBUG:
            print('# Transactor Evaluation ( evaluate all )')

        changed_actions = self._find_actions_to_test()

        if EDEBUG:
            print('Found changed actions -> ', changed_actions)
            print()

        actions = []

        changed_keys = list(set(self.values.keys_changed()).
                            intersection(
                            set(self.key_conds_xref.keys())))

        if changed_keys:
            if EDEBUG:
                print('Changed keys ', changed_keys)

            self.evaluate_all_conds()

            if EDEBUG:
                print('Evaluated conditions: ', bin(self.cond_evals))
                print()

            for i, xref in enumerate(self.action_trigger_xref):
                if all_of(xref[1], self.cond_evals):  # trigger
                    if EDEBUG:
                        print(
                          f'Action {i} triggered: {xref[1]:>08b} -> {xref[0]}')
                    if xref[0] not in actions:
                        if EDEBUG:
                            print(f"Action '{xref[0]}' added to actions list.")
                        actions.append(xref[0])
                    else:
                        if EDEBUG:
                            print(f"Duplicate action '{xref[0]}' not added to actions list.")

        else:
            pass  # debugging

        if self.conflict_sets and actions:   # any actions to test

            actions_set = set(actions)
            for conflict_set in self.conflict_sets:
                if len(set(actions_set).intersection(conflict_set)) > 1:
                    raise IOEngineError(
                        'Conflicting actions in action list ', actions)

        for action in actions:
            if EDEBUG:
                print('Adding action to agenda: ', action, '\n')
            self.add_agenda(Run(action))

    def engine_info(self):

        einfo = []
        out = einfo.append

        out('IOEngine Info: External and Internal Structures')
        out('')

        out(f'Engine Type: {self.__class__}')
        out('')

        out('Condition CMacro() expansions')
        out('cond_macros: ')
        for k, v in self.cond_macros.items():
            out(f"  {k}:     CMacro('{k}') -->:")
            for c in v:
                out(f'    {c}')
            out('')
        out('')

        out("Expanded conditions:   ( action: [Conditions] ) ")
        out('')
        for k, v in self.conditions.items():
            out(f'  {k}:')
            # out('v[0] is list', v[0])
            for conds in v:
                # out('DEBUG ', conds)
                for cond in conds:
                    out(f'  {cond}')
                out('')
        out('')

        out('condition_set:')
        for i, cond in enumerate(self.condition_set):
            out(f'  cond {i}  {cond}')
        out('')

        out('action_trigger_xref: ')
        for i, at_xref in enumerate(self.action_trigger_xref):
            out(f'  action {i}:  0b{at_xref[1]:>09b} -> {at_xref[0]}')
        out('')

        '''
        out('cond_actions_xref: (inverted action_trigger_xref)')
        for i, ref in enumerate(self.cond_actions_xref):
            out(f'  cond {i}   {ref:010b}')
        out('')
        '''

        '''
        out(f'Keys used, mapped to values dict {bin(self.keys_used)}')
        out('')
        '''

        out('key_conds_xref: value key used in conditions -> cond_set.')
        for key, cond in self.key_conds_xref.items():  # tuples
            out(f'  {key:16}  {cond:010b}')
        out('')

        out('conflict sets:')
        out(f'  {self.conflict_sets}')
        out('')

        return '\n'.join(einfo)
 
saved_actions = 0   # action tests saved by using monitor alg vs. transactor, kludgy
        
class MonitorEngine(IOEngineBase):
    """Monitor Engine is optimized [needs testing] for rulsets larger
       than 20-30 where data values and condition using the values,
       for floats particularly, that may not change from one binding
       cycle to the next.
    """

    # Attrs exported in to_dict method
    _export_attrs = ['mapper', 'evaluator', 'conditions', 'read_keys',
                     'cond_macros', 'conflict_sets', 'condition_set',
                     'action_trigger_xref', 'cond_actions_xref', 'key_conds_xref',
                     'cond_keys_xref', 'keys_used', 'last_known_cond_evals' ]

    def __init__(self, *args, **kwargs):

        super().__init__(*args, **kwargs )
        
        """ Actions run on the last cycle, if index not in diffFalse, still True,
            add slot to action tests """
        
        self.actions_last_cycle: list[int] = []     # note is stateful 

        # action-to-cond(trigger) xref,when int matches current eval, do action

        # self.action_trigger_xref:list[str, int] = self._build_action_trigger_xref()

        self.cond_actions_xref: list[int] = self._build_cond_actions_xref()

        cond_keys: list[tuple] = self._build_cond_keys()

        # key-to-condition xref,
        self.key_conds_xref: dict[str.int] = self._build_key_conds_xref()

        # condition-to-keys xref, Not used yet

        self.cond_keys_xref:list = self._build_cond_keys_xref()

        self.keys_used:int = self._build_keys_used()

        if EDEBUG:
            used_changed = self.keys_used & self.values.changed
            print('Values used and changed: ', bin(used_changed), '-> bit_index values.changed.' )
            for index in bit_indexes(used_changed):
                key = self.values.vkeys[index]
                print(f'  {key}  {self.values[key]}')
            print()

        if EDEBUG:
            print('Engine Info')
            print(self.engine_info())
            print()



    def _find_actions_to_test(self) -> list[int]:
        """For 'monitor mode' engine, there are two basic situations:
        
           The first situation only binds net changes and their dependencies.
           Find *potentially* changed triggers for actions.

           changed value keys -> changed conditions,
                                 evaluate changed condtions -> changed actions.

           Returns a list of action indexes for re-test in action_trigger_xref.
           The action trigger may fire ( match ) or not.
           
           The second situtation is where the are no changed value keys but
           an action that ran last cycle has no conditions that went from True
           to False.  There are no changes so keep going ... in this case,
           the action will always trigger.
           
           It's big, complicated and a bit messy. In most situations,
           Transactor may perform better except when:
           - low volatility in underlying values
           - many rules ( >30 ) but only a few conditions change each cycle,
             due to narrow value ranges, for instance.
        """
        
        def find_changed_keys() -> list[int]:
        
            return [ self.values.vkeys[index] for index in
            bit_indexes(self.values.changed & self.keys_used)]
            
        def find_changed_conditions(changed_keys:list[str]) -> int:
            conds_changed = 0
            for key in changed_keys:
                conds_changed |= self.key_conds_xref[key]
            return conds_changed
                
        def evaluate_changed_conditions(conds_changed:int) -> int:
        
            new_cond_evals = self.cond_evals

            # Set bit with result of eval ( eval -> True = 1, False = 0 )
            for cond_index in bit_indexes(conds_changed):
                if EDEBUG: print(f'  testing cond {cond_index} -> {self.condition_set[cond_index]}')
                new_cond_evals = bitslice_set(
                                     new_cond_evals,
                                     cond_index,
                                     1,
                                     int(self.evaluate_cond(
                                           self.condition_set[cond_index])))
                                           
            return new_cond_evals
            
        def find_changed_actions(cond_eval_diff_true: int) -> int:
            actions_changed = 0
            for cond_index in bit_indexes(cond_eval_diff_true):
                if EDEBUG: print(f'  cond {cond_index} {self.cond_actions_xref[cond_index]:010b}')
                actions_changed |= self.cond_actions_xref[cond_index]
                
            return actions_changed
            

        if EDEBUG: print('--> finding actions to test\n')

        if EDEBUG:
            print(f'Values changed:  {self.values.changed:012b}')
            print(f'Values used:     {self.keys_used:012b}')

        changed_keys = find_changed_keys()

        if EDEBUG:
            print('Keys changed:         ', self.values.keys_changed())
            print('Keys changed and used ', changed_keys)
            

        # map value dict keys to conditions ( where used ), accumulate

        if changed_keys:  # changed and used
            conds_changed = find_changed_conditions(changed_keys)
        else:
            conds_changed = 0
            if EDEBUG: print('--> No keys changed.')

        if EDEBUG:
            print(f'Conditions changed:   {conds_changed:010b}')
            print()
            
        if conds_changed:  # conditions changed
            new_cond_evals = evaluate_changed_conditions(conds_changed)
        else:
            new_cond_evals = self.cond_evals
            
        # evaluate potentially changed conditions
 
        old_cond_evals = self.cond_evals
        self.last_known_cond_evals = self.cond_evals

        if EDEBUG: print()

        cond_eval_diff= diff(self.cond_evals, new_cond_evals)
        
        # new evals to 0->1, filter out 1->0, will not tigger action 
        cond_eval_diff_t = diffTrue(self.cond_evals, new_cond_evals)
        cond_eval_diff_f = diffFalse(self.cond_evals, new_cond_evals)

        # On first pass, need cond diffs from changed keys to get actions,
        # but won't bind other T/F cond evals, force init.

        if self.cond_evals == 0:
            self.evaluate_all_conds()  # assume is first pass
            if EDEBUG:
                print(f'-> Initializing cond_evals from 0 to {self.cond_evals:010b}')
                print()
        else:
            self.cond_evals = new_cond_evals

        if EDEBUG:
            print(f'old_cond_evals:      {old_cond_evals:10b}')
            print(f'new_cond_evals:      {new_cond_evals:10b}')
            print(f'cond_eval_diff:      {cond_eval_diff:10b}')
            print(f'cond_eval_diffTrue:  {cond_eval_diff_t:10b}')
            print(f'cond_eval_diffFalse: {cond_eval_diff_f:10b}')
            print()

        if cond_eval_diff_t == 0:  # no change to cond eval, no actions
            if EDEBUG: print('--> No conditions changed.')
            actions_changed = 0
        else:
            # map changed conditions to actions where used, accumulate
            if EDEBUG: print('--> Find changed actions')
            actions_changed = find_changed_actions(cond_eval_diff_t)

            
        # find action run last cycle with no changed conditions,
        # they are still still true, that is action.conditions not in
        # diffFalse. This is backchaining rather that forwardchaining.
        
        actions_to_test: list[int] = bit_indexes(actions_changed)
        
        if EDEBUG: print(f'Find continuing actions - last actions {self.actions_last_cycle}')
       
        if EDEBUG: print(f'diffFalse = {bin(cond_eval_diff_f)}') 
        for slot in self.actions_last_cycle:   # if any
            if none_of(self.action_trigger_xref[slot][1], cond_eval_diff_f):
                if slot not in actions_to_test:
                    if EDEBUG:  print(f'Adding continued action {slot} to test actions' )
                    actions_to_test.append(slot)  # redundant, will always succeed
                    
        return actions_to_test        
         
       
    def run_cycle(self):
        """Run a binding cycle for iomapper.  This is the main entry
           point into IOEngine.

           As set up, it runs in 'montitor mode', using _find_actions_to_test."""

        global saved_actions

        self.mapper.read_into_values(self.read_keys)   # state changing

        if EDEBUG:
            print()
            print('Updated value dict: ')
            print(self.values)
            print()

        if EDEBUG:
            print('# Monitor Evaluation  ( evaluate by changes )')

        # test engine type.  If 'monitor', else range(len(action_trigger_xref))

        changed_actions = self._find_actions_to_test()
        self.actions_last_cycle = []  # consumed

        if EDEBUG:
            print('Found changed actions -> ', changed_actions)
            saved = len(self.action_trigger_xref) - len(changed_actions)
            print(f'Saved testing {saved} actions.')
            print()
            saved_actions += saved

        actions = []

        # changed_keys = list(set(self.values.keys_changed()).
        #                  intersection(set(self.key_conds_xref.keys())))

        if changed_actions:
            if EDEBUG: print('Changed actions ', changed_actions)

            if EDEBUG:
                print('Evaluated conditions: ', bin(self.cond_evals))
                print()

            for i in changed_actions:
                action = self.action_trigger_xref[i][0]
                xref = self.action_trigger_xref[i][1]
                if all_of(xref, self.cond_evals):    # trigger
                    if EDEBUG: print(f'Action {i} triggered: {xref:>08b} -> {action}')
                    if action not in actions:
                        if EDEBUG: print(f"Action '{action}' added to actions list.")
                        actions.append(action)
                        self.actions_last_cycle.append(i)
                    else:
                        if EDEBUG: print(f"Duplicate action '{action}' not added to actions list.")

        else:
            pass  # debugging

        if self.conflict_sets and actions:   # any actions to test

            actions_set = set(actions)
            for conflict_set in self.conflict_sets:
                if len(set(actions_set).intersection(conflict_set)) > 1:
                    raise IOEngineError(f'Conflicting actions in action list ', actions)

        for action in actions:
            if EDEBUG: print('Adding action to agenda: ', action)
            self.add_agenda(Run(action))



    def engine_info(self):

        einfo = []
        out = einfo.append

        out('IOEngine Info: External and Internal Structures')
        out('')

        out(f'Engine Type: {self.__class__}')
        out('')

        out('Condition CMacro() expansions')
        out('cond_macros: ')
        for k, v in self.cond_macros.items():
            out(f"  {k}:     CMacro('{k}') -->:")
            for c in v:
                out(f'    {c}')
            out('')
        out('')

        out("Expanded conditions:   ( action: [Conditions] ) ")
        out('')
        for k, v in  self.conditions.items():
            out(f'  {k}:' )
            if isinstance(v[0], list):
                # out('v[0] is list', v[0])
                for conds in v:
                    # out('DEBUG ', conds)
                    for cond in conds:
                        out(f'  {cond}')
                    out('')
            else:
                # out('v[0] is not list', v[0])
                for cond in v:
                    out(f'  {cond}')
                out('')
        out('')

        out('condition_set: list[Condition]')
        for i, cond in enumerate(self.condition_set):
            out(f"  'cond {i}'   {cond}")
        out('')

        out('conflict sets: list[set]')
        out(f'  {self.conflict_sets}')
        out('')
        
        out(f'actions_last_cycle:    {self.actions_last_cycle}')
        out(f'last_known_cond_evals: {bin(self.last_known_cond_evals)}')
        out('')

        out('action_trigger_xref: list[tuple[str,int]] ')
        for i, at_xref in enumerate(self.action_trigger_xref):
            out(f"  'action {i}'  {at_xref[0]}  <--  0b{at_xref[1]:>09b}")
        out('')

        out('cond_actions_xref: list[int] (inverted action_trigger_xref)')
        for i, ref in enumerate(self.cond_actions_xref):
            out(f"  'cond {i}'   {ref:010b}")
        out('')

        out(f'Keys used, mapped to values dict: int {bin(self.keys_used)}')
        out('')

        out('key_conds_xref:  dict[str,int], value key used in conditions -> cond_set.')
        for key, cond in self.key_conds_xref.items():  # tuples
            out(f'  {key:16}  {cond:010b}')
        out('')

        out('cond_keys_xref: list[int], condition using value keys. Inverse of key_conds_xref.')
        for i, ck_xref in enumerate(self.cond_keys_xref):  # tuples
            out(f"  'condition {i}'  {ck_xref:014b}")
        out('')



        return '\n'.join(einfo)
        

class RuleSetLoader(JSONFileLoader):
    """Load/save a rule set from a json file.
       Creates file with Transactor format which
       uses a subset of possible sttibutes, although
       xrefs generally don't need pre/post processing.
    """

    # override class defaults
    _def_dir = 'rulesets'
    _def_filename = 'ioenginetest'

    _def_iomappers = {'IOMapper': IOMapper}
    _def_evaluators = {'Evaluator': Evaluator}

    def __init__(self,
                 iomappers: dict = None,
                 evaluators: dict = None,
                 *args, **kws):

        super().__init__(*args, **kws)

        self.iomapper: dict = self._def_iomappers
        self.evaluator: dict = self._def_evaluators

        if iomappers:
            self.iomapper.update(iomappers)
        if evaluators:
            self.evaluator.update(evaluators)

        if EDEBUG:
            print('In RuleSetLoader __init__')

    def prepare_types(self, json_dict: dict) -> dict:
        """Prepare non-jasonable types for save."""

        def prepare_conditions():
            """Fix for mpy JSON error. Not converting namedtuple
               values in dict to list."""

            conditions: dict = json_dict['conditions']
            new_cond_dict = dict()

            for k, v in conditions.items():
                new_conds = []
                for conds in v:
                    new_list = []
                    for cond in conds:
                        new_list.append(list(cond))
                    new_conds.append(new_list)

                new_cond_dict[k] = new_conds

            return new_cond_dict

        new_dict = {}
        new_dict.update(json_dict)  # copy

        new_dict['conflict_sets'] = [list(s) for s
                                     in json_dict['conflict_sets']]

        # reference class name -> str, must be static stateless or trigger
        # instance creation / restoration, mapper in this case where
        # mapper instance can be overridden by ioeng.from_dict
        new_dict['mapper'] = json_dict['mapper'] .__class__.__name__
        new_dict['evaluator'] = json_dict['evaluator'].__class__.__name__

        if is_micropython():   # JSON error,
            # manually flatten list of namedtuples to list of lists
            new_dict['conditions'] = prepare_conditions()
            new_dict['condition_set'] = [list(cond)
                                         for cond
                                         in json_dict['condition_set']]

            for k, conds in json_dict['cond_macros'].items():
                conds_list = []  # [ list(cond) for cond in conds ]
                for cond in conds:
                    conds_list.append(list(cond))
                new_dict['cond_macros'][k] = conds_list

        return new_dict

    def restore_types(self, json_dict: dict) -> dict:
        """Restore iomapper, evaluator, sets, Condition namedtuples."""

        def restore_conditions():

            conditions: dict = json_dict['conditions']
            new_cond_dict = dict()

            for k, v in conditions.items():
                new_conds = []
                for conds in v:
                    new_list = []
                    for cond in conds:
                        new_list.append(Condition(*cond))
                    new_conds.append(new_list)

                new_cond_dict[k] = new_conds

            return new_cond_dict

        new_dict = {}
        new_dict.update(json_dict)  # copy

        # new instances, may be overridden in ioe.load_from_dict
        new_dict['mapper'] = self.iomapper[new_dict['mapper']]()
        new_dict['evaluator'] = self.evaluator[new_dict['evaluator']]()

        new_dict['action_trigger_xref'] = [(a, t)
                                           for a, t
                                           in new_dict['action_trigger_xref']]

        for k, conds in new_dict['cond_macros'].items():
            conds_list = []  # [ Condition(*cond) for cond in conds ]
            for cond in conds:
                conds_list.append(Condition(*cond))

            new_dict['cond_macros'][k] = conds_list

        new_dict['conditions'] = restore_conditions()
        new_dict['conflict_sets'] = [set(s)
                                     for s in json_dict['conflict_sets']]
        new_dict['condition_set'] = [Condition(*cond)
                                     for cond in json_dict['condition_set']]

        return new_dict



if __name__ == '__main__':

    from fan_mapper import BasicFanIOMapper

    # EDEBUG = False
    EDEBUG = True
    iomapper.EDEBUG = True

    iom = BasicFanIOMapper()

    # Resolve references to underlying objects in IOMapper via values dict.
    # The way the example is set up, all values and constants come directly
    # from values dict.  Basic python types, int, str, float, boolean and
    # lists of basic types are all acceptable on the rhs.  Sets and tuples
    # are not directly jsonable.  See RuleSetLoader prepare/restore types.

    a_conditions = { 'fan_on' : [[Condition('fan_state', 'eq', 'fan_OFF' ),
                                Condition('room_temp', 'gt', 'upper_limit')],
                                # OR
                               [Condition('fan_state', 'eq', 'fan_OFF' ),
                                Condition('switch_state', 'eq', 'switch_ON')]],

                  'fan_off': [Condition('fan_state', 'eq', 'fan_ON' ),
                              Condition('switch_state', 'eq', 'switch_OFF'),
                              Condition('room_temp', 'lt', 'lower_limit')],
                              
                  'always_run' : [Condition('always_run', 'eq', True )]
                  }

    conflicts = ['fan_state', {'switch_on', 'switch_off'}]

    ioeng = TransactorEngine(iom,
                             conditions=a_conditions,
                             conflict_sets=conflicts)

    checkstats(ioeng.values)

    print('### Starting IOEngine Run ###')
    print()

    def erun(ioe, limit):
        """Basic Controller Function"""

        n = 1
        while n <= limit:

            print('### Running cycle:', n, '\n')
            ioe.run_cycle()
            
            if n == 2:
                print('-> Injecting set always_run True into agenda')
                ioe.add_agenda(SetVal('always_run', True))

            if n == 4:
                print()
                print('-> Injecting switch_on into agenda')
                ioe.add_agenda(Run('switch_on'))
                print()
                
            if n == 6:
                print('-> Injecting set always_run False into agenda')
                ioe.add_agenda(SetVal('always_run', False))

            if n == 8:
                print()
                print('-> Injecting switch_off into agenda')
                ioe.add_agenda(Run('switch_off'))
                print()

            print('agenda ', ioe.agenda)
            print()

            n += 1

    erun(ioeng, 12)

    print()
    print('End ioeng.run.')
    print()

    checkstats(ioeng.values)

    print()
    print('=====   Test of Save/Load RuleSet   ===== \n')
    print('  * ioeng.to_dict -> rulesetloader prepare types and save to file')
    print('  * rulesetloader.load file and restore types ->')
    print('  * pass to ioeng.load_from_dict')
    ioedict = ioeng.to_dict()
    print('Dict from ioeng.to_dict: \n')
    for k, v in ioedict.items():
        print(k, ':  ', v)
        print()

    loader = RuleSetLoader(iomappers={'BasicFanIOMapper': BasicFanIOMapper})

    loader.save(ioedict)
    print('--> Saved ioe_dict to json \n')
    print('--> deleting ioeng instance')

    del (ioeng)

    print('Testing load json  file from ioenginetest.json')

    print('loader create from_dict to build new IOEngine instance \n')
    from_dict = loader.load()

    print('Original dict == Restored dict ---> ', ioedict == from_dict)
    print()

    if ioedict != from_dict:
        print('Checking for diffs ')
        for k, v in ioedict.items():
            if v != from_dict[k]:
                print('key: ', k)
                print('orig:    ', v)
                print('restored:', from_dict[k])
    print()

    # print('IOEngine -> ioedict:')
    # print(ioedict)

    print('from_dict -> IOEngine')
    print(from_dict)
    print()

    print('Create new instance of IOEngine from restored json file \n' )
    ioeng2 = TransactorEngine( mapper=iom, from_dict=from_dict )
    print()
    print('ioeng2 engine_info')
    print(ioeng2.engine_info())

    EDEBUG = True

    print('Run engine 3 cycles ... see if it still works \n')

    erun(ioeng2, 3)
    
    print('End YtansactorEngine from restored json file \n')
    
    del(ioeng2, iom)
    
    print('=====  Creating MonitorEngine instance ===== \n')
    
    iom = BasicFanIOMapper()
    
    ioeng3 = MonitorEngine(iom,
                           conditions=a_conditions,
                           conflict_sets=conflicts)

    checkstats(ioeng3.values)
    
    print('Run MonitorEngine 8 cycles  \n')

    erun(ioeng3, 8)

        
    print('End Monitor Engine test\n')
    
    


    print('THE END')

