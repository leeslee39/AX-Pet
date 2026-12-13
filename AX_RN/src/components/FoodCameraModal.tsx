import { useRef } from 'react';
import {
  ActivityIndicator,
  Modal,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { CameraView, useCameraPermissions } from 'expo-camera';

type Props = {
  visible: boolean;
  missionTitle?: string;
  onClose: () => void;
  onCapture: (uri: string) => void;
};

export default function FoodCameraModal({ visible, missionTitle, onClose, onCapture }: Props) {
  const [permission, requestPermission] = useCameraPermissions();
  const cameraRef = useRef<CameraView>(null);

  const takePhoto = async () => {
    if (!cameraRef.current) return;
    try {
      const photo = await cameraRef.current.takePictureAsync({ quality: 0.6 });
      if (photo?.uri) onCapture(photo.uri);
    } catch (e) {
      console.log('[FoodCameraModal] 촬영 실패:', e);
    }
  };

  return (
    <Modal visible={visible} animationType="slide" onRequestClose={onClose}>
      <View style={styles.container}>
        {!permission ? (
          <View style={styles.center}>
            <ActivityIndicator size="large" color="#FF6B2C" />
          </View>
        ) : !permission.granted ? (
          <View style={styles.center}>
            <Text style={styles.permText}>음식 사진 인증을 위해 카메라 권한이 필요해요</Text>
            <TouchableOpacity style={styles.permBtn} onPress={requestPermission} activeOpacity={0.85}>
              <Text style={styles.permBtnText}>카메라 권한 허용</Text>
            </TouchableOpacity>
            <TouchableOpacity onPress={onClose}>
              <Text style={styles.closeLink}>닫기</Text>
            </TouchableOpacity>
          </View>
        ) : (
          <>
            <CameraView ref={cameraRef} style={StyleSheet.absoluteFill} facing="back" />

            {/* 상단 미션 안내 */}
            <View style={styles.topBar}>
              <Text style={styles.topTitle} numberOfLines={1}>
                {missionTitle ?? '음식 사진 인증'}
              </Text>
              <Text style={styles.topHint}>음식이 잘 보이게 담아 촬영해 주세요</Text>
            </View>

            {/* 하단 컨트롤 */}
            <View style={styles.bottomBar}>
              <TouchableOpacity style={styles.cancelBtn} onPress={onClose} activeOpacity={0.8}>
                <Text style={styles.cancelText}>취소</Text>
              </TouchableOpacity>

              <TouchableOpacity style={styles.shutter} onPress={takePhoto} activeOpacity={0.8}>
                <View style={styles.shutterInner} />
              </TouchableOpacity>

              <View style={styles.cancelBtn} />
            </View>
          </>
        )}
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#000000' },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32, gap: 16, backgroundColor: '#111111' },
  permText: { color: '#FFFFFF', fontSize: 15, textAlign: 'center', lineHeight: 22 },
  permBtn: { backgroundColor: '#FF6B2C', borderRadius: 24, paddingHorizontal: 28, paddingVertical: 14 },
  permBtnText: { color: '#FFFFFF', fontSize: 15, fontWeight: '700' },
  closeLink: { color: '#AAAAAA', fontSize: 14, marginTop: 8 },

  topBar: {
    position: 'absolute',
    top: 64,
    left: 0,
    right: 0,
    alignItems: 'center',
    gap: 4,
    paddingHorizontal: 24,
  },
  topTitle: { color: '#FFFFFF', fontSize: 17, fontWeight: '700' },
  topHint: { color: 'rgba(255,255,255,0.75)', fontSize: 13 },

  bottomBar: {
    position: 'absolute',
    bottom: 48,
    left: 0,
    right: 0,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-around',
    paddingHorizontal: 24,
  },
  cancelBtn: { width: 64, alignItems: 'center' },
  cancelText: { color: '#FFFFFF', fontSize: 15, fontWeight: '600' },
  shutter: {
    width: 74,
    height: 74,
    borderRadius: 37,
    borderWidth: 5,
    borderColor: '#FFFFFF',
    alignItems: 'center',
    justifyContent: 'center',
  },
  shutterInner: { width: 56, height: 56, borderRadius: 28, backgroundColor: '#FF6B2C' },
});
