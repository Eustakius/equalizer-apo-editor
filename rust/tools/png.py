"""Turn the .ppm pictures in a folder into .png files."""
import glob, os, sys
from PySide6.QtGui import QImage

for path in glob.glob(os.path.join(sys.argv[1], "*.ppm")):
    QImage(path).save(path[:-4] + ".png")
    os.remove(path)
