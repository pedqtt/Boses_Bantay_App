import { KeyboardAwareScrollView } from "react-native-keyboard-controller";
import { Text } from "@/components/AppText";
import { useState } from "react";
import { View, ActivityIndicator, Pressable } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { router } from "expo-router";
import { isPhoneRegistered, normalizePhone } from "@/lib/api/auth";
import { getPhoneError } from "@/lib/validation";
import { PhoneInput } from "@/components/PhoneInput";
import { AuthBackButton as BackButton } from "@/components/auth/AuthScreenFrame";
import { useShowAuthBack } from "@/lib/auth-back";
import { AuthDivider } from "@/components/auth/AuthScreenFrame";
import { useAuthScroll, authContent, AUTH_SPACER } from "@/components/auth/AuthScreenFrame";
import { AuthScreenFrame as ScreenBackground, AuthFormCard, authStyles } from "@/components/auth/AuthScreenFrame";
import { AuthLink } from "@/components/auth/AuthLink";
import { AuthActionGroup } from "@/components/AuthActionGroup";

/**
 * Step 1 of "forgot password": confirm the number actually has an account
 * before sending it into the OTP screen (mode="reset") — reusing
 * isPhoneRegistered here (the same check register.tsx uses to block
 * duplicates) the other way around, to block a number that has *no*
 * account from going any further, instead of only discovering that after
 * a resident types in a code and lands on the reset-password screen for
 * nothing.
 */
export default function ForgotPasswordScreen() {
  const authScroll = useAuthScroll();
  useShowAuthBack();
  const [viewportH, setViewportH] = useState(0);
  const [phone, setPhone] = useState("");
  const [phoneError, setPhoneError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);

  // Scrollable form content keeps large accessibility text reachable.

  async function handleSendCode() {
    const formatError = getPhoneError(phone);
    setPhoneError(formatError);
    if (formatError) return;

    setChecking(true);
    try {
      const exists = await isPhoneRegistered(phone);
      if (!exists) {
        setPhoneError("Walang account na naka-rehistro gamit ang numerong ito.");
        return;
      }

      // Normalized ("+639171234567"), same as register.tsx's push into
      // this same OTP screen - keeps the displayed number and the value
      // reset-password.tsx eventually receives consistent with the
      // signup flow instead of one path passing raw local digits and the
      // other passing the +63 form.
      router.push({
        pathname: "/(auth)/otp",
        params: { phone: normalizePhone(phone), mode: "reset" },
      });
    } finally {
      setChecking(false);
    }
  }

  return (
    <View style={{ flex: 1 }}>
      <ScreenBackground scrollY={authScroll.scrollY}>
      <View style={{ flex: 1 }}>

        {/* Nav + heading act as the header at top, the field group is
            centered in the space below it, the action cluster as the
            last item. */}
        {/* 24 top - the back button supplies its own visual offset from
            the edge. */}
        <KeyboardAwareScrollView ref={authScroll.ref} onScroll={authScroll.onScroll} scrollEventThrottle={16} className="flex-1" keyboardShouldPersistTaps="handled" bottomOffset={24} onLayout={(e) => setViewportH(Math.round(e.nativeEvent.layout.height))} contentContainerStyle={authContent({ minHeight: viewportH > 0 ? viewportH - AUTH_SPACER : undefined, flexGrow: viewportH > 0 ? 0 : 1, paddingHorizontal: 20, paddingTop: 24, paddingBottom: 8 }, 24)}>
          <AuthFormCard style={{ flex: 1 }}>

            <View>
              <Text variant="screenTitle" className="text-[24px] font-bold text-[#0B1B4D] tracking-tight mb-2">
                Nakalimutan ang Password?
              </Text>
              <Text className="text-[14px] text-[#6B7893] leading-5">
                Padadalhan namin kayo ng code para makapag-set ng bagong password.
              </Text>
            </View>
            <AuthDivider />

            <View>
              <PhoneInput appearance="boxed"
                label="Numero ng Mobile"
                digits={phone}
                onChangeDigits={(d) => {
                  setPhone(d);
                  if (phoneError) setPhoneError(getPhoneError(d));
                }}
                onBlur={() => setPhoneError(getPhoneError(phone))}
                error={phoneError}
                returnKeyType="send"
                onSubmitEditing={handleSendCode}
              />
            </View>

            <View style={{ marginTop: "auto", paddingTop: 28 }}>
              <AuthActionGroup
                secondary={
                  <View className="flex-row flex-wrap justify-center items-center" style={{ columnGap: 12, rowGap: 10, paddingVertical: 2 }}>
                    <Text variant="secondary" style={{ color: "#52617A" }}>Naalala na ang password?</Text>
                    <AuthLink label="Mag-login" onPress={() => router.replace("/(auth)/login")} />
                  </View>
                }
              >
                <Pressable
                  onPress={handleSendCode}
                  disabled={checking}
                  className={`rounded-[14px] min-h-[54px] justify-center items-center overflow-hidden ${checking ? "bg-[#647392]" : "bg-brand active:opacity-95"}`}
                >
                  {checking ? (
                    <ActivityIndicator color="white" />
                  ) : (
                    <Text variant="body" className="text-white font-semibold text-[18px]">Magpadala ng Code</Text>
                  )}
                </Pressable>
              </AuthActionGroup>
            </View>
        </AuthFormCard>
        </KeyboardAwareScrollView>
      </View>
      </ScreenBackground>
    </View>
  );
}
