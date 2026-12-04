### BitWiseApps

A toolkit for creating small footprint, high performance applications with Binary Logic on Python and MicroPython platforms.

All programs herein are 'under development', some parts maybe at the mid-moving-toward-late beta phase, others not.

Almost all of them will run under both Python 3.9+ and MicroPython 1.20+ on the RP Pico and Arduino Nano ESP32.

The directory structure:

#### bitwise dir >

Current work-in-progress modules:

**ioengine.py**: A prototype of an Event-Condition-Action engine to drive the IOMapper class.  The status of this module is appproaching beta.  I have it set up to produce massive amounts of output, in sort of a 'visible engine' mode.  Once the code base stabilizes, I'll get rid of the print statements and do abbreviated logging instead.  In the meantime, set your terminal scroll-back to at least 1000 lines.

It's a complicated little beast with lots of sharp edges and rough patches, but it runs well on Python and fairly well on micropython with **looong** load times building the major internal cross reference structures.  [ Note: preliminary testing seems to indicate that the bulk of load latency is coming from building imported classes and garbage collection rather than building internal structures.  We'll see. ]     

IOEngine demonstates what may be an useful application of binary indexing to build small logic engines.  BIRM Technology ( Binary Indexing Run Mad ) !

 See the [IOEngine](https://github.com/billbreit/BitWiseApps/wiki/IOEngine) wiki page.

**fan_engine.py**: An extended demo of the 'Transactor' version IOEngine which uses a simple retest all action triggers each binding cycle.  It also demonstrates the flattening effect of a rule-based approach to orchestrating the interaction of multiple control levels.  This is the rule-based engine implementation of the fan_example.py demo.

The IOengine and Fan Engine Demo are in mid-stage development.  The real struggle from here on is going to be maintaining simplicity, keeping a small memory footprint, say under 60K in a practical usage scenario. 

**fan_monitor.py**: A demo of the 'Monitor' version of the IOEngine.  It uses a more sophisticated and fairly tricky algorithm by detecting changes in the values dictionary and chasing dependencies to the action trigger rules, only testing actions where triggering conditions might have changed from false to true in the previous binding cycle.  The algorithm also accounts for a second situation where no underlying values changed for running actions that are still true, that is, if none of its conditions have changed to false, then keep going.

All in all, it seems to save testing of about 30% of actions across cycles, at the cost of significant overhead. My guess is that the break-even point is about 20-30 action rules, depending on the volatility of values used in triggers.  [ Needs Testing ! ]. 

Note that while Monitor engine breaks the straight O(N^2) performance characteristic for CPU utilization, it is still O(N^2) for memory consumption, an important consideration for micro-controller deployment.    

The basic IOEngine modules may also provide a basis for a simulation of a fairly complicated solar-powered water pump, to serve wildlife in deep drought situations.  See [Water for Wildlife project](https://github.com/billbreit/BitWiseApps/wiki/WaterForWildlife).

**iomapper.py**: A module for generalizing external bind requests, saving a lot of gory details about call structure and parameters.  With a little synchronization logic thrown into the mix, it provides a foundation for a fairly simple process engine.

IOMapper needs critical attention in two areas: marshaling/shoehorning parameters and handling exceptions.  Currently, the mapper is doing nothing to handle exceptions.  To keep the controller/process engine moving, it may be better to let the caller do the deciding, or maybe just 'neuter' the exceptions into error messages in the values_dict.  Explicitly raising IOMapper exceptions should probably be limited to the initial validation of iomap.

Another major issue is debugging the definition of the IOMap.  The IOMapper approach is as bug-free as the equivalent Python code would be, which is to say not bug free.  The advantage is that the definition bugs are all in one place rather than scattered through multi-Ks of code.  There a few tools to help debug a particular iomap - there need to be more.  See [IOMapper](https://github.com/billbreit/BitWiseApps/wiki/IOMapper) wiki page.

**fan_example.py**: This is Option B for deployment, converting the action triggers 'rules' into straight Python if statements.  It run faster and smaller, but lacks any flexibility in loading rule sets or ability to add action triggers dynamically.  


#### bitwise/lib directory >

A base of common core Python/MicroPython libraries, slowly enlarging.  Note: the '/lib' directory is in the default sys.path for micropython, the 'micropythonic standard'.

**tuplestore.py** - TupleStore is a multilist structure of columns and rows based on ListStore, a list of list structure with column names, defaults and a suite of list-like row operations.  TupleStore has a namedtuple_factory that can emit rows of typed namedtuples.  Intended to be quick and flexible: any row of any column can be of any valid Python type.  Also allows indexing of immutable values ( values that can be dict keys ) and bitwise operations for fast queries.  For a demo, go the the /tests directory and run as 'python tuplestore_test.py' ( same for other modules ).
    
**tablestore.py** - a relational-like structure based on TupleStore with restrictions that implement:

*Python Types*: enforce column type for any Python type that can be stored/recovered from JSON. 

*Persistence*: save and restore a list of lists structure to/from a JSON file.  Restore tuple and namedtuple types not recognized by json.

*Uniqueness Constraints*: a key column or set of columns must form a unique key, in effect, naming a row.

*Referential Integrity*: When multiple tables are defined within the DataStore class, the relationships between ( single column ) keys in tables are maintained: every child key must have a parent key and no parent with children can be deleted.

**vdict.py** - VolatileDict for tracking changes to values in a dictionary.  Also provides read-only ( write-once ) locks on key values and full locks (_thread.LockType) on thread updates.  In a MicroPython environment, provides a slightly faster alternative to mpy OrderedDict ( default dict is not ordered ).

#### bitwise/lib/core directory >

Core libraries. such as *functools*. that are not implemented in the MicroPthon standard library.  Some are renamed. such as *itertools* to *gentools*, to aviod confusion.  Other are specialized such as the *bitops* module,   

#### bitwise/tests directory >

Basic tests/demos of major components:

**tuplestore, tablestore and vdict tests**:  taking tuplestore, tablestore and vdict out for a spin.  Much more fun than writing unit tests, although it may wind up with unit tests eventually.

**rpzc_demo.py**: An extended demo of DataStore.  A non-trivial demo database of 7 tables and maybe 40 rows.

> Budgets are tight, tensions are mounting, the entrenched old guard may be facing a life-or-death power struggle with younger members.  A time of revolution looms !

But not in this version of the demo.  Once I figure out an idiom for generator queries, then let slip discord and mayhem in the Raspberry Pi Zero Club. 

**testinit333.py**: A temporary test for a initialize filesystem function, still in development

#### bitwise/dev directory >

Experimental test stuff, mostly for bitwise/binary operations.

The file system init ( fsinit ) experiment has been a huge hastle.  MircoPython has no relative import, so I have struggled mightly to find a general solution to the import problems that plagued Python 2 and early Python 3.  Just when it seems fixed, phuuut, it's not !  Still looking for the sweet spot ...  

Most programs run in a small memory footprint, a base of about 40K, usable on anything from Raspberry Pi Pico and ESP32 microcontrollers to ... who knows what ( Windows and Linux, not sure about Mac ). 

The current version is somewhere around 0.6.0. no matter what the code may say.  The last major update was release of the the MonitorEngine class in ioengine.py in November 2026.

See [Home Wiki Page](https://github.com/billbreit/BitWiseApps/wiki)
