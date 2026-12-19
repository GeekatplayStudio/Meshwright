"""
Meshwright ComfyUI Custom Node Installer — Geekatplay Studio
Installs the Geekatplay-3D-MeshFix custom node package into ComfyUI's custom_nodes folder.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE_SOURCE_DIR = os.path.join(REPO_ROOT, "comfyui_nodes", "Geekatplay-3D-MeshFix")
FOLDER_NAME = "Geekatplay-3D-MeshFix"
# What earlier versions put in examples/, now in example_workflows/. Both folders would be listed
# in ComfyUI's templates, so an old file goes on an update, unless it was changed since.
OLD_EXAMPLES = {"mesh_fix_workflow.json": "bcf062b4ce381deb691f27ec355876b5241d6229", "sample_model.obj": "bb792b2bc223114bdf25d5810b9ed64499c5032a"}


def meshwright_launch_command(frozen=None, executable=None, root=REPO_ROOT) -> list[str] | None:
    """The command that starts this Meshwright (a model path is added after it): the
    installed Meshwright.exe, or, run from source, the project's Python with the launcher."""
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    executable = executable or sys.executable
    if frozen:
        return [executable] if os.path.isfile(executable) else None
    launcher = os.path.join(root, "packaging", "launcher.py")
    if not os.path.isfile(launcher):
        return None
    for python in (os.path.join(root, ".venv", "Scripts", "pythonw.exe"),
                   os.path.join(os.path.dirname(executable), "pythonw.exe"), executable):
        if os.path.isfile(python):
            return [python, launcher]
    return None


def fixed_drives() -> list[str]:
    """The computer's own disks, as in C:\\. Network and removable drives can take seconds to answer."""
    if os.name != "nt":
        return []
    import ctypes
    kernel = ctypes.windll.kernel32
    letters = kernel.GetLogicalDrives()
    drives = [f"{chr(65 + n)}:\\" for n in range(26) if letters >> n & 1]
    return [d for d in drives if kernel.GetDriveTypeW(d) == 3]


def remove_old_examples(dest_folder: str) -> None:
    folder = os.path.join(dest_folder, "examples")
    for name, known in OLD_EXAMPLES.items():
        path = os.path.join(folder, name)
        try:
            with open(path, "rb") as handle:
                found = hashlib.sha1(handle.read().replace(b"\r\n", b"\n")).hexdigest()
            if found == known:
                os.remove(path)
        except OSError:
            continue
    try:
        os.rmdir(folder)                               # only when nothing is left in it
    except OSError:
        pass


def detect_comfyui_installations() -> list[str]:
    """Finds common ComfyUI install directories on Windows."""
    candidates = []

    # Environment variable
    env_path = os.environ.get("COMFYUI_PATH")
    if env_path and os.path.isdir(env_path):
        candidates.append(os.path.abspath(env_path))

    # Common Windows locations
    user_home = os.path.expanduser("~")
    local_appdata = os.environ.get("LOCALAPPDATA", "")

    search_roots = [
        user_home,
        local_appdata,
        *fixed_drives(),
        os.path.join(user_home, "Desktop"),
        os.path.join(user_home, "Downloads"),
    ]

    folder_patterns = [
        "ComfyUI",
        "ComfyUI_windows_portable",
        "ComfyUI_windows_portable\\ComfyUI",
        "comfyui",
    ]

    for root in search_roots:
        if not root or not os.path.isdir(root):
            continue
        for pat in folder_patterns:
            target = os.path.abspath(os.path.join(root, pat))
            if os.path.isdir(target):
                # Check for standard ComfyUI signature (main.py, custom_nodes, or execution.py)
                has_marker = (
                    os.path.isdir(os.path.join(target, "custom_nodes")) or
                    os.path.isfile(os.path.join(target, "main.py")) or
                    os.path.isdir(os.path.join(target, "ComfyUI", "custom_nodes"))
                )
                if has_marker and os.path.normcase(target) not in map(os.path.normcase, candidates):
                    candidates.append(target)

    return candidates


def resolve_custom_nodes_dir(path: str) -> str:
    """
    Given any ComfyUI folder or custom_nodes path, resolves the exact custom_nodes directory.
    """
    cleaned = os.path.abspath(path.strip().strip('"').strip("'"))

    if os.path.basename(cleaned).lower() == FOLDER_NAME.lower():
        # User pointed directly to the node folder
        return os.path.dirname(cleaned)

    if os.path.basename(cleaned).lower() == "custom_nodes":
        return cleaned

    # Check subdirectories
    sub1 = os.path.join(cleaned, "custom_nodes")
    if os.path.isdir(sub1):
        return sub1

    sub2 = os.path.join(cleaned, "ComfyUI", "custom_nodes")
    if os.path.isdir(sub2):
        return sub2

    # If neither exists but path looks like ComfyUI root, suggest creating custom_nodes there
    return os.path.join(cleaned, "custom_nodes")


def install_nodes(target_path: str) -> dict:
    """
    Installs the Geekatplay-3D-MeshFix custom node package to target ComfyUI path.
    """
    custom_nodes_dir = resolve_custom_nodes_dir(target_path)
    os.makedirs(custom_nodes_dir, exist_ok=True)

    dest_folder = os.path.join(custom_nodes_dir, FOLDER_NAME)
    os.makedirs(dest_folder, exist_ok=True)

    if not os.path.isdir(NODE_SOURCE_DIR):
        return {
            "success": False,
            "error": f"Node source directory not found: {NODE_SOURCE_DIR}"
        }

    # Copy files
    for root, dirs, files in os.walk(NODE_SOURCE_DIR):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        rel_path = os.path.relpath(root, NODE_SOURCE_DIR)
        dest_root = os.path.join(dest_folder, rel_path) if rel_path != "." else dest_folder
        os.makedirs(dest_root, exist_ok=True)

        for file in files:
            src_file = os.path.join(root, file)
            dst_file = os.path.join(dest_root, file)
            shutil.copy2(src_file, dst_file)

    remove_old_examples(dest_folder)

    # Generate meshwright_config.json linking back to this app
    venv_dir = os.path.join(REPO_ROOT, ".venv")
    cfg = {
        "meshwright_root": REPO_ROOT.replace("\\", "/"),
        "meshwright_venv": venv_dir.replace("\\", "/") if os.path.isdir(venv_dir) else ""
    }
    # How the nodes start Meshwright: in the background to do their work, or its window.
    launch = meshwright_launch_command()
    if launch:
        cfg["meshwright_launch"] = launch
    cfg_file = os.path.join(dest_folder, "meshwright_config.json")
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)

    sample_workflow = os.path.join(dest_folder, "example_workflows", "mesh_fix_workflow.json")

    return {
        "success": True,
        "destination": dest_folder,
        "custom_nodes_dir": custom_nodes_dir,
        "sample_workflow": sample_workflow
    }


def main():
    parser = argparse.ArgumentParser(description="Install Meshwright custom nodes for ComfyUI.")
    parser.add_argument("--comfy-path", type=str, default="", help="Path to ComfyUI installation or custom_nodes folder")
    parser.add_argument("--check", action="store_true", help="Only detect ComfyUI installations and report")
    args = parser.parse_args()

    print("=" * 60)
    print("  Meshwright Studio - ComfyUI nodes - Geekatplay Studio")
    print("=" * 60)

    found = detect_comfyui_installations()

    if args.check:
        print("\nDetected ComfyUI installations:")
        if not found:
            print("  None detected automatically.")
        else:
            for p in found:
                print(f"  * {p}")
        return

    chosen_path = args.comfy_path.strip()

    if not chosen_path:
        if found:
            print("\nFound ComfyUI installations on this computer:")
            for idx, p in enumerate(found, 1):
                print(f"  [{idx}] {p}")
            print(f"  [{len(found) + 1}] Enter custom path...")
            print("  [0] Cancel")

            choice = input(f"\nSelect an option [1-{len(found) + 1}] (default 1): ").strip()
            if not choice:
                choice = "1"

            if choice == "0":
                print("Installation canceled.")
                return

            try:
                num = int(choice)
                if 1 <= num <= len(found):
                    chosen_path = found[num - 1]
                else:
                    chosen_path = input("Enter path to your ComfyUI or custom_nodes folder: ").strip()
            except ValueError:
                chosen_path = choice
        else:
            chosen_path = input("\nEnter path to your ComfyUI or custom_nodes folder: ").strip()

    if not chosen_path:
        print("No path provided. Installation aborted.")
        sys.exit(1)

    print(f"\nInstalling custom nodes to: {chosen_path} ...")
    res = install_nodes(chosen_path)

    if res["success"]:
        print("\n" + "=" * 60)
        print("  INSTALLATION SUCCESSFUL!")
        print("=" * 60)
        print(f"Custom nodes folder: {res['destination']}")
        print(f"Sample workflows:    {os.path.dirname(res['sample_workflow'])}")
        print("\nIn ComfyUI:")
        print("1. Close ComfyUI and start it again to load the nodes.")
        print("2. Open Templates, choose Geekatplay-3D-MeshFix, and pick a workflow.")
        print("=" * 60)
    else:
        print(f"\nError during installation: {res.get('error')}")
        sys.exit(1)


if __name__ == "__main__":
    main()
