Provenance
==========

Overview
--------

BioBB can record the provenance of its executions as
`RO-Crate 1.1 <https://www.researchobject.org/ro-crate/specification/1.1/index.html>`_ crates, following
the `Workflow Run RO-Crate <https://www.researchobject.org/workflow-run-crate/>`_ profiles (version 0.5):

- **Block level**: each building block execution writes a
  `Process Run Crate <https://w3id.org/ro/wfrun/process/0.5>`_ describing the block, the wrapped
  software, the input and output files, the properties, the command line and the machine where it ran.
- **Workflow level**: the block crates are merged into a
  `Provenance Run Crate <https://w3id.org/ro/wfrun/provenance/0.5>`_ with the workflow script, its
  steps and the files linking them.

Provenance is disabled by default. When it is enabled, the hostname and the username are recorded in the
execution environment, unless the ``provenance_user_host`` property is ``False``. File paths are recorded
as they are: absolute paths in file ids, command lines and properties (ie:
``/home/<user>/project/structure.pdb``) can contain them too. Review the crates before publishing them.

Block provenance
----------------

Enable the ``provenance`` property in any building block:

.. code-block:: python

    from biobb_gromacs.gromacs.pdb2gmx import pdb2gmx

    pdb2gmx(input_pdb_path='structure.pdb',
            output_gro_path='structure.gro',
            output_top_zip_path='topology.zip',
            properties={'provenance': True})

or for all the blocks using the :doc:`global properties <global_properties>`:

.. code-block:: python

    from biobb_common import biobb_global_properties
    biobb_global_properties['provenance'] = True

From the command line, add ``provenance: true`` to the configuration file passed with ``--config``.

Each execution writes its crate to ``<provenance_path>/<step>_<ClassName>_<timestamp>/ro-crate-metadata.json``,
together with an HTML preview (``ro-crate-preview.html``). ``<provenance_path>`` is the
``provenance_path`` property or, by default, ``<path>/provenance``, where ``<path>`` is the ``path``
property of the block or the current directory. ``<step>`` is the step name of the configuration file
(ie: ``step3_sander_mdrun_minH``), omitted when the block has none. In workflow loops, the steps read with
``ConfReader.get_prop_dic(prefix=...)`` (ie: one directory per mutation) are named with their prefix:
``A:Gly4Lys/step3_mutate``, in the directory name ``A_Gly4Lys_step3_mutate``, so each iteration has its own
name in the crates, the graphs and the README. Input and output files are referenced by their absolute
``file://`` URI and never copied.
Block crates are therefore a record tied to the machine where the block ran. To move or share the
provenance, use a workflow crate (see below), which references the files inside its directory with
relative paths.

If the block raises an exception or returns a non-zero code, the execution is recorded as failed.
Errors while writing the provenance are logged as warnings and never stop the block.

Properties
~~~~~~~~~~

All of them can be set per block or as :doc:`global properties <global_properties>`:

=========================== =========== =======================================================================
Property                    Default     Description
=========================== =========== =======================================================================
``provenance``              ``False``   Write the RO-Crate of the execution.
``provenance_author``       ``None``    Author of the crate, recorded as the crate ``author`` and the
                                        ``agent`` of the execution: ``{"name": str, "orcid": str,
                                        "affiliation": str, "affiliation_url": str}``, only ``name`` is
                                        required. A string is used as the name.
``provenance_checksum``     ``True``    Add the ``sha256`` checksum and the ``quickhash`` (see
                                        `File quick check`_) of the input and output files.
                                        Directories are not hashed. Each file is read only once per
                                        process, ie: the output of a step that is the input of the next one.
                                        Set it to ``False`` to skip hashing large files (ie: trajectories).
``provenance_license``      ``None``    License of the workflow script in the workflow crate: SPDX
                                        identifier (ie: ``"MIT"``) or URL. Only read as a global property
                                        (or the ``license`` argument of ``workflow_provenance``,
                                        ``--license`` of ``biobb_provenance merge``).
``provenance_path``         ``None``    Directory of the block crates, by default ``<path>/provenance``
                                        (``<workflow path>/provenance`` inside ``workflow_provenance``).
                                        Set it as a global property to share it between the steps.
``provenance_user_host``    ``True``    Record the hostname, the username and the SLURM node list in the
                                        execution environment. Set it to ``False`` to leave them out.
=========================== =========== =======================================================================

.. code-block:: python

    biobb_global_properties.update({
        'provenance': True,
        'provenance_author': {'name': 'Jane Doe',
                              'orcid': 'https://orcid.org/0000-0002-1825-0097',
                              'affiliation': 'IRB Barcelona',
                              'affiliation_url': 'https://www.irbbarcelona.org/'},
        'provenance_license': 'MIT',
    })

The author is never recorded unless ``provenance_author`` is set. The publisher of the crates is always
the `BioExcel Centre of Excellence <https://bioexcel.eu/>`_.

Restart
~~~~~~~

When a block is skipped by the ``restart`` property because its outputs already exist, the latest
crate of a previous execution of the same block with the same outputs is reused, so the workflow crate
records how the outputs were really produced (also the crates of biobb_common 5.3.3 and older, named without
the prefix of the step). If there is no such crate (ie: the previous execution
did not record provenance), a crate of the skipped execution is written, with the description
"Skipped by the restart property" and without command line, wrapped software or environment. Its
simulation parameters (ie: the ``grompp.mdp`` of grompp) are generated again from the properties of the
block, so they are the ones of the restart, not necessarily the ones of the previous execution.
The duration of the previous execution is unknown, so it has no ``startTime`` and its ``endTime`` is the
last modification of its outputs (files inside output directories included), not the time of the restart.

This records the provenance of a workflow that already ran without it: run it again with ``restart``
inside ``workflow_provenance``. When all the steps are skipped, the workflow run is described as a
restart-only run, without ``startTime``. When only some are skipped, the start and end times of the
workflow run only cover the steps that ran (or were recorded) and its description says how many were
skipped. The README, the preview and the graph (dashed boxes) show these steps as "Skipped (restart)".

Workflow provenance
-------------------

Run the building blocks inside the ``workflow_provenance`` context manager:

.. code-block:: python

    from biobb_common.provenance import workflow_provenance

    with workflow_provenance(path='wf_output'):
        pdb2gmx(input_pdb_path='structure.pdb', output_gro_path='wf_output/structure.gro',
                output_top_zip_path='wf_output/topology.zip')
        editconf(input_gro_path='wf_output/structure.gro', output_gro_path='wf_output/box.gro')

The context manager enables provenance for all the blocks executed inside it and, on exit, writes
``wf_output/ro-crate-metadata.json``, a ``README.md`` and an HTML preview (``ro-crate-preview.html``).
The block crates are written to ``wf_output/provenance/``, unless the blocks set ``provenance_path``,
so the workflow crate and its block crates are in the same directory.
Existing ``README.md`` or ``ro-crate-preview.html`` files not written by biobb are never overwritten.
Both include the Mermaid graph of the workflow. Graphs over the default limits of Mermaid (500 edges or
50000 characters, ie: workflows with loops) are drawn as a summary, with the iterations of a step as a
single step ``<name> ×<n>`` and only the workflow inputs and outputs. The preview can draw the full
graph on demand (slow for large graphs), and ``biobb_provenance graph`` writes it to a file.
The workflow script (by default the script being executed, if it is a file: not in notebooks or with
``python - < workflow.py``) is copied into the crate directory. Files
inside the crate directory are referenced with relative paths, so the directory can be moved or shared
as a whole. Files that are no longer at their path when the crate is written (ie: renamed or removed by
the workflow script) keep their absolute ``file://`` URI: they are not part of the crate.

The global properties are not modified: only the blocks executed by the same thread (or asyncio task)
are recorded and collected. To include blocks executed in other threads, run them in a copy of the
context:

.. code-block:: python

    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    with workflow_provenance(path='wf_output'), ThreadPoolExecutor() as executor:
        executor.submit(contextvars.copy_context().run, pdb2gmx, input_pdb_path='structure.pdb', ...)

Nested ``workflow_provenance`` contexts write their own workflow crate, and their blocks are also part
of the outer workflow crate.

The steps are ordered by start time and connected through their files: when the output of a step is
the input of another step, both refer to the same file entity.

Block crates can also be merged afterwards, ie: when the steps run in different processes or SLURM jobs:

.. code-block:: python

    from biobb_common.provenance import find_block_crates, merge_block_crates

    merge_block_crates(find_block_crates('wf_output'), 'wf_output', workflow_file='workflow.py')

Files written several times
~~~~~~~~~~~~~~~~~~~~~~~~~~~

A path can be written by several steps, ie: a pipeline of blocks that write to the same file, or a loop
that renames the output of each step to ``tmp.pdb`` to be the input of the next one. Each write is a
version of the file, with its own entity, and each step reads the version written last before it:

- The last version keeps the id of the path if the file is still there with the same size. The earlier
  versions (and the last one, if the file is not there) have the id ``<file URI>#version-<n>``
  (``<directory URI>/#version-<n>/`` for directories, ie: the ``haddock_wf_data`` of the biobb_haddock
  steps, as Dataset ids end with ``/``): their content is no longer in the crate. All of them have their ``version`` number and the graphs, the
  README and the preview label them as ``out.pdb (version 2)``.
- With ``provenance_checksum``, a file renamed by the workflow script (ie: ``os.rename``) is linked to
  the version it comes from, which has the same ``sha256``. Without checksums the renamed file is an
  input of the next step that no step produced.
- An input read by several steps without being written in between is a single entity.

Zip files of the workflow script
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Workflow scripts often extract the zip written by a step for the next steps (ie: the Canal output of
``biobb_wf_dna_helparms``, the frames of ``biobb_wf_pmx_tutorial``), or zip the outputs of several steps
for the next one (ie: with ``file_utils.zip_list``). These operations are not building blocks, so
``merge_block_crates`` infers them from the content of the files, to keep the steps linked:

- An input that no step produced, with the ``sha256`` and size of a member of a zip written by a
  previous step, was extracted from it: a step *Extraction of <zip>* goes from the zip to the files.
- A zip input that no step produced, whose members have the ``sha256`` and size of outputs of previous
  steps, was made from them: a step *Creation of <zip>* goes from those outputs to the zip.
- A member with the same name as the file is preferred, the name can have a prefix (ie:
  ``file_1_<name>`` of ``zip_list``). Without ``provenance_checksum`` the names must match and the
  CRC-32 of the file on disk is compared, so the files removed by the script are not linked.
- Only the zips still on disk with the recorded size are read.

These steps are marked as inferred: their tool is ``#workflow-script-zip`` and their description and the
description of the workflow run say so. Their time is the end of the last step they depend on, the real
time of the operation is not recorded.

Files changed by the workflow script
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A workflow script or a notebook cell can change a file between the step that writes it and the step
that reads it, ie: ``biobb_wf_amber_abc_setup`` fixes the spacing of the pressure in ``sander.eq6.log``
before ``process_mdout`` parses it. The step reads another content than the one written, so
``merge_block_crates`` infers a step *Modification of <file>* from the version written to the version
read, if no other link explains the new content: a file renamed over it with the content of an output
is linked by checksum (see `Files written several times`_), a member of a zip by its extraction. The
change is detected by the ``sha256`` or, without ``provenance_checksum``, by the size only. These steps
have the tool ``#workflow-script-edit``, their time is the end of the step that wrote the file, and the
change itself is not recorded.

Steps on different machines
~~~~~~~~~~~~~~~~~~~~~~~~~~~

A workflow can run on several machines, ie: the setup on a workstation and the MD on an HPC cluster,
with the block crates copied to a single directory and merged with ``merge_block_crates`` or
``biobb_provenance merge``. Each machine has its own execution environment entity (see
`Execution environment`_). The files have different paths on each machine, so the steps are linked
in two ways:

- **Path mapping**: ``path_map`` (``--path-map OLD=NEW`` in the command line, repeatable) replaces the
  beginning of the file paths of the block crates before linking them. Only files that exist at the new
  path are mapped: files that were not copied back (ie: the MD log) keep their original ``file://`` id.

  .. code-block:: python

      merge_block_crates(find_block_crates('wf_output'), 'wf_output', workflow_file='workflow.py',
                         path_map={'/gpfs/scratch/user/md_setup': '/home/user/md_setup'})

  .. mermaid:: provenance_path_map.mmd

- **Checksum**: with the ``provenance_checksum`` property, an input that no step produced is linked to
  the output of a previous step with the same ``sha256`` and size, even with another name. Empty files
  and directories are not linked by checksum.

The steps are ordered by time, so the clocks of the machines should be synchronized. Times with
different time zones are compared correctly.

When the steps ran on several machines, the graph colors the steps by machine and adds a "Machines"
legend: ``Machine <n>: <hostname> (SLURM cluster <name>, job <id>)`` (only ``Machine <n>`` without
``provenance_user_host`` or SLURM). The machines are numbered and colored as the columns of the
"Execution environment" table of the preview, and the README lists them with their color, description
and steps.

Example
~~~~~~~

Workflow crate of the `GROMACS MD setup <https://github.com/bioexcel/biobb_wf_md_setup>`_ workflow
(26 steps of biobb_chemistry, biobb_structure_utils, biobb_model, biobb_gromacs and biobb_analysis,
with short simulations), run with ``workflow_provenance`` and ``provenance_checksum``:

- `HTML preview <_static/provenance_example/ro-crate-preview.html>`_ (``ro-crate-preview.html``)
- `RO-Crate metadata <_static/provenance_example/ro-crate-metadata.json>`_ (``ro-crate-metadata.json``)

The grompp steps record the parameters of the ``grompp.mdp`` files they generated (see
`Simulation parameters`_). The local path of the execution was replaced by ``/home/user/md_setup``,
and the hostname and username by ``workstation`` and ``user``.

Command line
------------

The ``biobb_provenance`` command merges, draws and validates the crates:

.. code-block:: bash

    # Merge all the block crates found inside wf_output into a workflow crate
    biobb_provenance merge wf_output -o wf_output -w workflow.py

    # Merge block crates of a cluster, whose files were in /gpfs/scratch/user/wf
    biobb_provenance merge wf_output -o wf_output -w workflow.py -m /gpfs/scratch/user/wf=/home/user/wf

    # Print the workflow graph in Mermaid format, or write it to a file
    biobb_provenance graph wf_output
    biobb_provenance graph wf_output -o workflow.md

    # Validate a crate (requires: pip install roc-validator)
    biobb_provenance validate wf_output

    # Check that the files are the ones recorded in the crate: size and quickhash (--strict: also sha256)
    biobb_provenance verify wf_output

Graph formats are chosen by the output file extension: ``.mmd`` (Mermaid), ``.md`` (Mermaid inside a
Markdown code block, rendered by GitHub), ``.dot`` (Graphviz) and any format supported by Graphviz
(``.svg``, ``.png``, ``.pdf``...), which requires the ``graphviz`` Python package and the Graphviz
binaries: ``conda install python-graphviz`` installs both. Steps are drawn as boxes, files as
parallelograms, failed steps in red (a thick red border when they are colored by machine), steps skipped
by the restart property with a dashed border and, if the steps ran on several machines, with one color
per machine and a legend.

This is the graph of a two-step GROMACS workflow (pdb2gmx and editconf):

.. mermaid:: provenance_example.mmd

Validation uses `rocrate-validator <https://github.com/crs4/rocrate-validator>`_, which is not a
dependency of biobb_common. By default it checks the ``REQUIRED`` requirements of the
``process-run-crate`` profile for block crates and the ``provenance-run-crate`` profile for workflow
crates; use ``--severity RECOMMENDED`` for a stricter check.

File quick check
----------------

With ``provenance_checksum``, each file records a ``quickhash`` next to its ``sha256``: a check that a
file is the recorded one (ie: the same trajectory after a copy or a move) without reading it whole. It is
an **identity check, not an integrity check**: changes in the bytes outside the samples go undetected,
the ``sha256`` stays the authoritative digest. No provenance standard (W3C PROV, RO-Crate, BagIt,
SPDX) defines a partial hash, so it is a custom term that stores the parameters of its scheme
with its value.

=========================== =======================================================================
Parameter                   Value (``algo`` ``xxh64-sample``, ``version`` 1)
=========================== =======================================================================
Hash                        XXH64, seed 0, as a lowercase hex digest (16 characters).
Size prefix                 Sampled files only: the file size in bytes as uint64 big-endian,
                            hashed first, so files of different sizes with the same samples do
                            not share a quickhash.
Samples                     ``sample_size`` (n) bytes, 32 MiB by default, at offsets ``0``,
                            ``floor((size - n) / 2)`` and ``size - n``, hashed in that order without
                            separators.
Small files                 Files smaller than ``3n`` (96 MiB by default) are hashed whole, as
                            they are: the plain XXH64 of the file (``xxhsum -H1``, the hash of the
                            MDDB workflow cksum). The samples never overlap nor run past the end of
                            the file.
=========================== =======================================================================

The default sample size is chosen for molecular dynamics trajectories, the large files of the workflows:
32 MiB holds complete frames of a 1 million atom system in the usual formats (XTC ~3.8 MB per frame;
DCD, AMBER NetCDF or TRR ~12 MB), so a change to some atoms of every frame (ie: the periodic images
of a ligand fixed) is detected even when the file size does not change. Structures, topologies and the
other files smaller than 96 MiB are hashed whole: a same-size edit (ie: a renamed residue) is detected.
Checking a large file reads 96 MiB, about 0.15 s from a local SSD.

``biobb_provenance verify`` and ``biobb_common.provenance.quickhash.verify_file`` check a file in this order:

1. Its size against ``contentSize``: ``size_mismatch`` if it differs, without reading the file.
2. The scheme (``algo`` and ``version``): ``unsupported_scheme`` if it is not supported, unless the
   check is strict, which then only compares the ``sha256``.
3. Its quickhash, computed with the ``sample_size`` of the record (not the current default):
   ``quickhash_mismatch`` if it differs.
4. With ``--strict`` (``strict=True``), its ``sha256``: ``sha256_mismatch`` if it differs.

Otherwise the status is ``match``. The `MDDB workflow <https://github.com/mmb-irb/MDDB-workflow>`_
implements the same scheme, so its files can be checked against the biobb provenance: both
implementations are tested against the same golden vectors.

Recorded metadata
-----------------

Block crate
~~~~~~~~~~~

=========================== =======================================================================
Entity                      Content
=========================== =======================================================================
``CreateAction``            Start and end time, status (``CompletedActionStatus`` or
                            ``FailedActionStatus`` with ``error``), command line as ``description``,
                            container image (``containerImage``) and ``executionEnvironment``.
``ContainerImage``          When the block runs in a container: registry, name, tag and ``sha256``
                            digest (Docker repository digest, or checksum of a local image file such
                            as a Singularity ``.sif``).
``SoftwareApplication``     The building block (``instrument``): name, biobb package version and
                            repository. Its ``@id`` is the block documentation page.
                            ``softwareRequirements`` points to the wrapped software.
Wrapped software            ``SoftwareApplication`` with name, version, license and ``url`` (the
                            anaconda.org, project or PyPI page of the package, also used in its ``@id``).
``File`` / ``Dataset``      Inputs (``object``) and outputs (``result``) with their EDAM format as
                            ``encodingFormat`` (a reference to the EDAM term, described as a
                            ``WebSite``), their size and, with ``provenance_checksum``, their
                            ``sha256`` and ``quickhash``.
``Person``                  With ``provenance_author``: crate ``author`` and action ``agent``,
                            identified by the ORCID, with its ``affiliation`` (``Organization``).
``Organization``            The BioExcel Centre of Excellence, crate ``publisher``.
``PropertyValue``           Documented properties of the block (``object``), simulation parameters (see
                            `Simulation parameters`_) and the execution environment: one
                            ``PropertyValue`` per machine (``#environment-<hash>``, named "execution
                            environment", with a short description as ``value``) whose values are its
                            ``valueReference``.
=========================== =======================================================================

Workflow crate
~~~~~~~~~~~~~~

All the entities of the block crates, plus:

=========================== =======================================================================
Entity                      Content
=========================== =======================================================================
``ComputationalWorkflow``   The workflow script (``mainEntity``), with its ``step`` list and the
                            building blocks it uses in ``hasPart``. It follows the `Bioschemas
                            ComputationalWorkflow <https://bioschemas.org/profiles/ComputationalWorkflow/1.0-RELEASE>`_
                            profile: ``version`` (git commit, or ``sha256:`` of the script if it is
                            not committed), ``url`` (the script in the git remote at that commit, or
                            its original ``file://`` URI), ``dateCreated``, ``creator`` (the
                            authors), ``sdPublisher`` (BioExcel), ``input``, ``output`` and, with
                            ``provenance_license``, ``license``.
``FormalParameter``         One per workflow input and output, linked from the files with
                            ``exampleOfWork``.
``HowToStep``               One per block execution, with its ``position``, the block as
                            ``workExample`` and, as ``name``, the step name of the configuration file
                            preceded by its prefix, if any (the ``alternateName`` of the block
                            ``CreateAction``), or the block name.
``ControlAction``           Links each ``HowToStep`` with the ``CreateAction`` of the block execution.
``CreateAction``            ``#workflow-run``: the whole execution. Its inputs are the files no step
                            produced and its outputs the files no step consumed. The authors of the
                            steps are its ``agent`` and the crate ``author``.
``OrganizeAction``          The orchestration by biobb_common, linking the control actions and the
                            workflow run.
``File``                    ``README.md`` (about the crate), with the steps, inputs, outputs and the
                            Mermaid graph.
=========================== =======================================================================

Wrapped software version
~~~~~~~~~~~~~~~~~~~~~~~~

The version of the wrapped software is detected from the first available source:

1. **container**: the tag of the container image, when the block runs in a container. Tags that are
   not versions (``latest``, ``serial``...) fall back to the documented version; the image digest is
   recorded in the ``ContainerImage``.
2. **conda**: the conda package that installed the binary (``binary_path``), read from the
   ``conda-meta`` directory of its environment without executing it.
3. **python** or **conda**: the Python distribution or conda package matching the first word of the
   documented name, ie: "Ambertools Cpptraj" matches ``ambertools``. Names that do not start with the
   package name are mapped in ``PACKAGE_NAMES`` (``provenance/software.py``), ie: "PyTorch" matches
   ``torch`` and "Open Babel" ``openbabel``.
4. **documentation**: the version documented in the docstring.

Only exact versions are recorded (ie: ``24.8``, ``v1.1.2``). A documented range such as ``>=20.0`` is
not a version: when no version is detected, the wrapped software has no ``softwareVersion`` and its
``description`` gives the documented requirement.

Execution environment
~~~~~~~~~~~~~~~~~~~~~

Operating system and kernel version, CPU architecture, CPU model and core count, total memory, Python
version, conda environment name, the SLURM job id, cluster name and node list, the NVIDIA GPU model,
count, memory and driver version (from ``nvidia-smi``), ``CUDA_VISIBLE_DEVICES`` when available and,
unless ``provenance_user_host`` is ``False``, the hostname and the username.

The core count and the memory are the ones of the whole machine (node). When the job can only use part
of them, the CPUs and the memory it was given are also recorded (``allocated_cpu_count`` and
``allocated_memory_bytes``): the CPUs the process is bound to (SLURM and cgroup CPU sets) limited by the
cgroup CPU quota, and the lowest cgroup memory limit of the process and its parent cgroups (ie: the SLURM
job), or the memory SLURM allocated (``SLURM_MEM_PER_NODE``, or ``SLURM_MEM_PER_CPU`` times
``SLURM_CPUS_ON_NODE``) if there is no cgroup limit.

The values are grouped in one entity per machine. Its id is a hash of all the values, so the steps run on
the same machine (and SLURM job) share it in the workflow crate, and the preview shows one column per
machine with its steps.

Simulation parameters
~~~~~~~~~~~~~~~~~~~~~

The parameters of the simulation parameter files are recorded as ``PropertyValue`` entities: GROMACS
``mdp`` files and Fortran namelists (``mdin`` and ``in`` files of AMBER or GOdMD, ie: ``&cntrl nstlim = 5000 /``
is recorded as ``cntrl.nstlim = 5000``; repeated namelists are numbered: ``wt[1].type``). Each file is a
``PropertyValue`` of the execution (``object``) named as the file, with its parameters as ``valueReference``.
Its description names the format after the software of the block, ie: "GOdMD namelist".

- **Generated files**: the files built by the blocks, ie: the ``grompp.mdp`` of grompp from
  ``simulation_type``, the input mdp and the ``mdp`` property, or the ``sander.mdin`` of sander. They are
  the parameters really used. They are read before the temporary files are removed, from the
  ``output_*_path`` attributes of the block that are not arguments, so the blocks need no changes.
- **Input files**: when the block generates no parameter file, the input files with these extensions
  are read (ie: an mdp used as it is), and the ``PropertyValue`` is linked to the file with ``subjectOf``.

Other ``in`` files (ie: tleap or cpptraj scripts) are not namelists and are not read. The values are
numbers when possible, otherwise text (ie: ``ref_t = "300 300"``).

GROMACS mdrun log
~~~~~~~~~~~~~~~~~

The ``md.log`` written by GROMACS mdrun (any output file of a block ending in ``.log`` whose first lines
name GROMACS mdrun, ie: the ``output_log_path`` of Mdrun) records how the simulation was really run.
Its values are recorded as one more ``PropertyValue`` of the execution, named as the log and linked
to it with ``subjectOf``:

- **Build**: GROMACS version, precision, MPI library, OpenMP support, GPU support, SIMD instructions,
  CPU and GPU FFT libraries, compilers and C++ flags, CUDA, SYCL, HIP or OpenCL versions and PLUMED support.
- **Run setup**: the hardware and GPUs detected, the GPU task mapping (ie: ``PP:0,PME:0``) and what
  runs on the GPU (short-range, PME, update), MPI ranks, OpenMP threads, domain decomposition grid,
  separate PME ranks, dynamic load balancing, the ``nstlist`` and ``rlist`` chosen by mdrun and the
  checkpoint a continued run was read from.
- **Seed**: the ``ld-seed`` of the tpr. When the mdp says ``ld-seed = -1``, grompp chooses one and the
  ``grompp.mdp`` only has the -1; this is the seed really used.

The log is read line by line. A run continued from a checkpoint appends a new header to the same log:
the values of the last one are kept. Absolute paths are replaced by their file name and the hostname
of the log is not recorded (see ``provenance_user_host``). The log itself is not copied, it is an output
of the step with its checksum.

How it is recorded
------------------

Building blocks need no provenance code. Every block implements ``run()``, and ``BiobbObject.launch()``,
which blocks do not override, executes it:

1. ``BiobbObject.open_logs()`` creates the step directory and the ``out_log`` and ``err_log`` of the block.
2. Inside the ``provenance.tracker.track()`` context it executes the steps of the block: ``check_properties()``,
   ``check_arguments()``, ``check_restart()``, which skips the execution if the ``restart`` property is set
   and the output files exist, ``prepare()``, ``stage_files()``, ``run()``, ``copy_to_host()``,
   ``remove_tmp_files()`` and the check of the output files. Without provenance the
   context does nothing. With it, it records the start and end times, the exit code (``self.return_code``,
   which ``launch()`` returns) or the exception and, after the execution, builds
   a ``BlockRecord`` from the attributes of the block (``io_dict``, documented properties, ``cmd``,
   container settings, wrapped software) and writes the block crate and its preview.
3. The logs are closed, also when any of the steps raises an exception.

``BiobbObject`` has two more connections with the provenance: ``restart_skips()`` tells if the execution
is skipped by the ``restart`` property, and ``remove_tmp_files()`` reads the generated parameter files
before removing them (see `Simulation parameters`_).

``workflow_provenance`` collects the block crates written inside its context and merges them on exit.
Errors writing the provenance are logged as warnings and never stop the block.

Terms
-----

Terms used in the crates that are not defined by schema.org or the
`workflow-run <https://w3id.org/ro/terms/workflow-run>`_ vocabulary:

.. raw:: html

    <span id="executionEnvironment"></span>

``executionEnvironment``
    ``PropertyValue`` describing the machine where a ``CreateAction`` was executed, with its values
    (``PropertyValue`` entities) as ``valueReference``. Crates written by previous versions of
    biobb_common link the values directly.

.. raw:: html

    <span id="quickhash"></span><span id="algo"></span><span id="sample_size"></span><span id="positions"></span><span id="size_prefix"></span><span id="small_file_rule"></span>

``quickhash``
    Sampled hash of a ``File`` (see `File quick check`_): a ``PropertyValue`` named ``quickhash``, with
    the hash as ``value`` and the parameters of its scheme: ``algo`` (``xxh64-sample``), ``version``
    (1), ``sample_size`` (n, in bytes), ``positions`` (offsets of the samples), ``size_prefix``
    (encoding of the size hashed first) and ``small_file_rule`` (files hashed whole). Its id is
    ``#quickhash-<value>``, shared by the files with the same content:

    .. code-block:: json

        {
          "@id": "#quickhash-5c2e9b7d1f3a8c46",
          "@type": "PropertyValue",
          "name": "quickhash",
          "algo": "xxh64-sample",
          "version": 1,
          "sample_size": 33554432,
          "positions": "0, floor((size-n)/2), size-n",
          "size_prefix": "uint64 big-endian, sampled files only",
          "small_file_rule": "size < 3n -> whole file, no size prefix",
          "value": "5c2e9b7d1f3a8c46"
        }

Limitations
-----------

- Only NVIDIA GPUs are recorded, and all the GPUs of the machine are listed, not only the ones used.
- The main workflow has a local file id, so rocrate-validator reports the RECOMMENDED check
  "SoftwareApplication id SHOULD be an absolute URI", which conflicts with Workflow RO-Crate (the main
  workflow must be a file of the crate).
- Workflows without a script (ie: Jupyter notebooks, or ``biobb_provenance merge`` without
  ``--workflow-file``) produce a crate that only conforms to Process Run Crate: a Workflow RO-Crate
  requires the workflow file. The steps, their links and the workflow run are still recorded, the
  workflow is a ``ComputationalWorkflow`` entity without file and it is not the ``mainEntity``.
- Configuration files generated by the blocks are not stored in the crate, ie: the GROMACS ``mdp`` or
  AMBER ``mdin`` files built from the ``simulation_type`` defaults and the ``mdp`` / ``mdin``
  properties. They are temporary files removed after the execution, only their parameters are recorded
  (see `Simulation parameters`_). Only GROMACS ``mdp`` files and namelists are parsed: other
  input or generated files (ie: tleap or cpptraj scripts) are not recorded as parameters.
- Only the blocks executed by the thread (or asyncio task) that entered ``workflow_provenance`` are
  collected, unless they run in a copy of its context (see `Workflow provenance`_). Blocks executed in
  other processes (ie: ``multiprocessing`` or SLURM jobs) only write their block crates if the
  ``provenance`` property is set for them, and those crates are only part of a workflow crate once
  merged with ``merge_block_crates`` or ``biobb_provenance merge``.
- Steps on different machines are ordered by time, so their order is wrong if the clocks of the
  machines are not synchronized. They are only linked when the paths are mapped (``path_map``) to files
  that exist on the merging machine, or by checksum, which requires ``provenance_checksum`` on all the
  machines. Files that were not copied back keep their ``file://`` id of the other machine.
- Steps skipped by the ``restart`` property without a previous crate have no start time: the duration
  of the original execution is unknown. Their end time is the last modification of the outputs, which
  changes if the files are copied without keeping their modification time (ie: ``cp`` without ``-p``).
- Only the building blocks are recorded: the operations of the workflow script (ie: ``os.rename``,
  ``shutil.copy``, other file formats than zip) are not steps. Their outputs are workflow inputs, unless
  they have the checksum of the output of a previous step (see `Files written several times`_) or of a
  zip member (see `Zip files of the workflow script`_), or they change a file written by a previous step
  (see `Files changed by the workflow script`_), and the files they read are workflow outputs.
- Data is never copied into the crates. Files outside the crate directory (all the files of a block
  crate, and the workflow inputs or outputs written outside the workflow directory) are referenced by
  their absolute ``file://`` URI. RO-Crate 1.1 allows data entities with absolute URIs, but recommends
  that they are directly downloadable, which ``file://`` URIs only are on the machine where the
  workflow ran. To share a complete crate, write the workflow outputs inside the ``workflow_provenance``
  directory (they are referenced with relative paths) and copy the inputs there.
