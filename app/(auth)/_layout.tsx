import { Stack } from "expo-router";
import { AuthChrome } from "@/components/auth/AuthScreenFrame";

export default function AuthLayout() {
  return (
    <AuthChrome>
    <Stack screenOptions={{ headerShown: false, animation: "fade", animationDuration: 180, contentStyle: { backgroundColor: "transparent" } }}>
      <Stack.Screen name="login" />
      <Stack.Screen name="register" />
      <Stack.Screen name="otp" />
      <Stack.Screen name="forgot-password" />
      <Stack.Screen name="reset-password" />
      <Stack.Screen name="upload-id" />
      <Stack.Screen name="pending" />
    </Stack>
    </AuthChrome>
  );
}