from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess
from launch.substitutions import LaunchConfiguration


def generate_launch_description():
    share = Path(get_package_share_directory('resQ_cem'))
    script = next((p / 'start.sh' for p in share.parents if (p / 'start.sh').is_file()), None)
    if script is None:
        raise RuntimeError('Ejecute install.sh desde el clon de ResQ.')
    return LaunchDescription([
        DeclareLaunchArgument('device_id', default_value='2'),
        ExecuteProcess(cmd=[str(script), '--camera', LaunchConfiguration('device_id')],
                       output='screen'),
    ])
