a = Analysis(["webapp.py"], datas=[("templates/*.html", "templates")])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="wf_tracker", console=True, upx=False)
