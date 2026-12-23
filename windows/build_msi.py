"""Build the per-user Windows x64 MSI with CPython 3.11/3.12's Windows Installer bindings."""
from pathlib import Path
import hashlib
import importlib.metadata as metadata
import sys
import tempfile
import uuid
import msilib as m
from msilib import schema, sequence

NAME = "MiniSkydive VN"
VERSION = "1.3.1"
UPGRADE = "{488D532F-2675-4070-A286-8A67DDEF5C6A}"
ROOT = Path(__file__).resolve().parents[1]


def guid(label):
    return "{"+str(uuid.uuid5(uuid.UUID(UPGRADE), label)).upper()+"}"


def notices(path):
    contents = ["MiniSkydive VN\nWindows customization by YIZ006, based on MiG-NJU/MiniSkydive.",
                (ROOT/"LICENSE").read_text(encoding="utf8")]
    for name in ("LICENSE.txt", "tcl/license.terms", "tcl/tk8.6/license.terms", "tcl/tcl8.6/license.terms"):
        file = Path(sys.base_prefix)/name
        if file.is_file():
            contents.append(file.read_text(encoding="utf8",errors="replace"))
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if name.lower() in {"skydive-agent","pytest","pip","setuptools","wheel"}:
            continue
        content = [f"{name} {dist.version}"]
        for file in dist.files or ():
            if any(file.name.lower().startswith(s) for s in ("license","copying","notice","thirdpartynotices")):
                if file.suffix.lower() not in ("",".txt",".md",".rst",".terms"):
                    continue
                item = Path(dist.locate_file(file))
                if item.is_file():
                    content.append(item.read_text(encoding="utf8",errors="replace"))
        contents.append("\n".join(content))
    path.write_text("\n\n".join(contents),encoding="utf8")


def installer_ui(db):
    m.add_data(db, "TextStyle", [("Normal","Segoe UI",9,None,0), ("Heading","Segoe UI",15,None,1)])
    m.add_data(db, "InstallUISequence", [
        (action,condition,order) for action,condition,order in sequence.InstallUISequence if order > 0
    ] + [("Welcome","NOT Installed",1100), ("Ready","NOT Installed AND NOT REMOVE",-1)])
    for dlg, heading, info, action in (
        ("Welcome","Install MiniSkydive VN",
         "Set up the Windows companion for your account. The app includes its own runtime and creates a Start menu shortcut. Enter your own API keys on first launch.", "Install"),
        ("Ready","MiniSkydive VN is ready",
         "Open MiniSkydive VN from Start to connect your AI providers. You can also launch it now.", "Open")):
        m.add_data(db,"Dialog",[(dlg,50,50,343,160,3,NAME,"Go","Go","Exit")])
        m.add_data(db,"Control",[
            (dlg,"Title","Text",17,15,310,27,3,None,"{\\Heading}"+heading,None,None),
            (dlg,"Details","Text",17,49,310,60,3,None,info,None,None),
            (dlg,"Rule","Line",0,116,343,1,3,None,None,None,None),
            (dlg,"Go","PushButton",180,128,70,21,3,None,action,"Exit",None),
            (dlg,"Exit","PushButton",257,128,70,21,3,None,"Cancel" if dlg=="Welcome" else "Close","Go",None)])
        m.add_data(db,"ControlEvent",[
            (dlg,"Go","EndDialog","Return","1",2),
            (dlg,"Exit","EndDialog","Exit" if dlg=="Welcome" else "Return","1",1)])
    m.add_data(db,"CustomAction",[("OpenApp",210,"AppExe",None)])
    m.add_data(db,"ControlEvent",[("Ready","Go","DoAction","OpenApp","1",1)])


def build(exe, destination, licenses):
    if not m.AMD64 or not exe.is_file():
        raise SystemExit("Requires x64 Python and a built MiniSkydive.exe")
    db=m.init_database(str(destination),schema,NAME,guid("product-"+VERSION),VERSION,"YIZ006")
    summary=db.GetSummaryInformation(10)
    summary.SetProperty(m.PID_WORDCOUNT,10)  # compressed, long filenames, limited privileges
    summary.SetProperty(m.PID_PAGECOUNT,500)
    summary.Persist()
    m.add_data(db,"Icon",[("MiniSkydive.exe",m.Binary(str(ROOT/"assets"/"MiniSkydive.ico")))])
    m.add_data(db,"Property",[
        ("ARPPRODUCTICON","MiniSkydive.exe"),
        ("UpgradeCode",UPGRADE), ("DefaultUIFont","Normal"), ("INSTALLLEVEL","1"),
        ("SecureCustomProperties","OLDER;NEWER"),("ARPNOMODIFY","1"),
        ("ARPURLINFOABOUT","https://github.com/YIZ006/MiniSkydive-support-VN")])
    m.add_data(db,"Upgrade",[
        (UPGRADE,None,VERSION,None,1,None,"OLDER"),
        (UPGRADE,VERSION,None,None,2,None,"NEWER")])
    m.add_data(db,"LaunchCondition",[
        ("Installed OR (VersionNT64 AND NOT NEWER)","Use Windows x64 and remove any newer version before downgrading.")])
    m.add_data(db,"InstallExecuteSequence",[
        (action,condition,1501 if action=="RemoveExistingProducts" else order)
        for action,condition,order in sequence.InstallExecuteSequence])
    m.add_data(db,"Directory",[
        ("TARGETDIR",None,"SourceDir"), ("LocalAppDataFolder","TARGETDIR","."),
        ("Apps","LocalAppDataFolder","Programs"), ("APPDIR","Apps","MINIVN|MiniSkydive VN"),
        ("ProgramMenuFolder","TARGETDIR",".")])
    m.add_data(db,"Feature",[("Main",None,NAME,"Desktop companion",1,1,"APPDIR",0)])
    m.add_data(db,"Component",[("App",guid("app"),"APPDIR",260,None,"Registered")])
    m.add_data(db,"FeatureComponents",[("Main","App")])
    m.add_data(db,"Registry",[("Registered",1,r"Software\YIZ006\MiniSkydiveVN","Version","[ProductVersion]","App")])
    m.add_data(db,"Shortcut",[("StartApp","ProgramMenuFolder","MINIVN|MiniSkydive VN",
                               "App","[#AppExe]",None,NAME,None,"MiniSkydive.exe",0,1,"APPDIR")])
    m.add_data(db,"RemoveFile",[("Folder","App",None,"APPDIR",2)])
    installer_ui(db)
    cab=m.CAB("payload.cab")
    for key,path,name in [("AppExe",exe,"MINIVN.EXE|MiniSkydive.exe"),
                          ("Notices",licenses,"LICENSES.TXT|Third-party licenses.txt")]:
        number,_=cab.append(str(path),path.name,key)
        m.add_data(db,"File",[(key,"App",name,path.stat().st_size,None,None,512,number)])
    cab.commit(db)
    db.Commit()


if __name__=="__main__":
    folder=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else ROOT/"dist"
    out=folder/f"MiniSkydive-VN-{VERSION}-x64.msi"
    with tempfile.TemporaryDirectory(dir=folder) as work:
        licenses=Path(work)/"licenses.txt"
        notices(licenses)
        build(folder/"MiniSkydive.exe",out,licenses)
    digest=hashlib.file_digest(out.open("rb"),"sha256").hexdigest()
    out.with_suffix(".msi.sha256").write_text(f"{digest}  {out.name}\n",encoding="ascii")
    print(out.name, out.stat().st_size, digest)
