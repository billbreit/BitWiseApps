
The ulib directory is for building micropython distribution libs ( ulib was the micropython standard until the 'lib' came along ).  MicroPython does not use a Python __cache__ system for compiled bytecode.  Instead it uses 'mpy-cross' to compile .mpy files, which MicroPython will use if the .py file is not availible.

The objective ( will be ) is to produce a 'lib' sub-directory with all the compressed .mpy file that are needed ( typical 60-80% of uncompressed size ).  The lib sub-directory can then be dragged and dropped to the storage space on the microcontroller, usually 2-8 megabytes.  Importing from .mpy files also reduces load times and garbage collection, sometimes dramatically.   

There may also be directories for pre-compiled versions of 'rolled dependencies', such as the MicroDot server, to be deployed as needed. 
