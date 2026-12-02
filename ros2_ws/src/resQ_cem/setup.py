from setuptools import find_packages, setup
import os
from glob import glob

package_name = 'resQ_cem'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        (os.path.join('share', package_name, 'weights'), glob('resQ_cem/weights/*.pt')),
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'), glob(os.path.join('launch', '*launch.[pxy][yma]*'))),
        (os.path.join('share', package_name), glob('urdf/*')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='jaaziel',
    maintainer_email='jaaziel@todo.todo',
    description='TODO: Package description',
    license='TODO: License declaration',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            'joy_teleop = resQ_cem.joy_teleop:main',
            'imu_node = resQ_cem.imu_node:main',
            'cam_publisher = resQ_cem.cam_publisher:main',
            'qr_detection = resQ_cem.qr_detection:main',
            'hazmat_detection = resQ_cem.hazmat_detection:main',
            'rosbag_enc = resQ_cem.rosbag_enc:main',
        ],
    },
)
