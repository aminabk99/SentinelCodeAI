import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

SAMPLE_DIFF = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,3 +1,6 @@
 import os
+password = "hunter2"
+def q(u):
+    return db.execute("SELECT * FROM t WHERE u=" + u)
 x = 1
"""
