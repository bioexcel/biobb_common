"""file_utils.unzip_list / unzip_top: zip member names that the shell would interpret are rejected.

The extracted paths end up unquoted in the command lines that CmdWrapper runs through a shell
(ie: grompp -p <top>), so a member named "topol$(sh posre.itp).top" would run posre.itp.
"""
import zipfile

import pytest

from biobb_common.tools import file_utils as fu


def make_zip(path, names):
    with zipfile.ZipFile(path, "w") as zip_f:
        for name in names:
            zip_f.writestr(name, "; content\n")
    return str(path)


@pytest.mark.parametrize("names", [
    ["topol.top", "posre.itp"],
    ["topol.top", "topol_Protein_chain_A.itp", "posre_Protein_chain_A.itp"],
    ["file_1_topol.top", "ligand+H.itp", "amber99sb-ildn.ff/forcefield.itp"],
    ["subdir/", "subdir/traj.1.xtc", "traj-2.trr"],
])
def test_unzip_list_plain_names(tmp_path, names):
    zip_file = make_zip(tmp_path / "in.zip", names)
    dest_dir = tmp_path / "out"
    file_list = fu.unzip_list(zip_file, dest_dir)
    assert file_list == [str(dest_dir.joinpath(name)) for name in names]
    assert all(dest_dir.joinpath(name).exists() for name in names)


@pytest.mark.parametrize("name", [
    "topol$(sh posre.itp).top",
    "topol`id`.top",
    "topol;id;.top",
    "topol|id.top",
    "topol&id.top",
    "topol>out.top",
    "topol<in.top",
    "topol'.top",
    'topol".top',
    "topol\\.top",
    "topol*.top",
    "topol?.top",
    "topol~.top",
    "topol{a,b}.top",
    "topol!.top",
    "topol#.top",
    "my topol.top",
    "topol\t.top",
    "topol\n.top",
    "topol\u00e9.top",
    "-topol.top",
    "dir/-topol.top",
    "../topol.top",
    "dir/../../topol.top",
    "./topol.top",
    "/tmp/topol.top",
    "dir//topol.top",
    "$(id)/topol.top",
])
def test_unzip_list_rejects_unsafe_names(tmp_path, name):
    zip_file = make_zip(tmp_path / "in.zip", ["posre.itp", name])
    dest_dir = tmp_path / "out"
    with pytest.raises(ValueError, match="Unsupported file name"):
        fu.unzip_list(zip_file, dest_dir)
    # Nothing is extracted, not even the valid members
    assert not dest_dir.exists() or not any(dest_dir.iterdir())


def test_unzip_top_rejects_command_substitution(tmp_path):
    marker = tmp_path / "marker.txt"
    zip_file = tmp_path / "shared_topology.zip"
    with zipfile.ZipFile(zip_file, "w") as zip_f:
        zip_f.writestr("posre.itp", f"echo injected > {marker}\n")
        zip_f.writestr("a$(sh posre.itp).top", "; topology\n")
    with pytest.raises(ValueError, match="Unsupported file name"):
        fu.unzip_top(str(zip_file), unique_dir=str(tmp_path / "sandbox"))
    assert not marker.exists()


def test_unzip_top_plain_names(tmp_path):
    zip_file = make_zip(tmp_path / "top.zip", ["posre.itp", "topol.top"])
    top_file = fu.unzip_top(zip_file, unique_dir=str(tmp_path / "sandbox"))
    assert top_file == str(tmp_path / "sandbox" / "topol.top")
