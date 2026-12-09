import cv2
import numpy as np

# abrir camara
camara = cv2.VideoCapture(1, cv2.CAP_DSHOW)

if not camara.isOpened():
    print("No se pudo acceder a la cámara en el índice 1.")
    exit()

# configuración de camara
camara.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
camara.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
camara.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

detector = cv2.QRCodeDetector()

while True:
    success, imagen = camara.read()
    
    if not success or imagen is None:
        print("Se interrumpió la señal de la cámara.")
        break

    detectado, textos, esquinas, qrbinario = detector.detectAndDecodeMulti(imagen)

    if detectado and esquinas is not None:
        for texto, esquina in zip(textos, esquinas):
            if texto.strip() != "":
                coordenadas = esquina.astype(int)
                cv2.polylines(imagen, [coordenadas], isClosed=True, color=(245, 83, 2), thickness=2)
                xtexto, ytexto = coordenadas[0]
                
                cv2.putText(
                    imagen, 
                    texto, 
                    (xtexto, max(25, ytexto - 10)), 
                    cv2.FONT_HERSHEY_COMPLEX,
                    0.8, 
                    (245, 83, 2), 
                    2
                )

    cv2.imshow('imagen', imagen)
    
    if cv2.waitKey(1) & 0xFF == 27:  # esc para salir
        break

camara.release()
cv2.destroyAllWindows()