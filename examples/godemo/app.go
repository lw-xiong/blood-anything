package godemo

import "strings"

func Slugify(text string) string {
	var out strings.Builder
	pending := false
	s := strings.ToLower(strings.TrimSpace(text))
	for i := 0; i < len(s); i++ {
		b := s[i]
		alnum := (b >= 'a' && b <= 'z') || (b >= '0' && b <= '9')
		if alnum {
			if pending && out.Len() > 0 {
				out.WriteByte('-')
			}
			pending = false
			out.WriteByte(b)
		} else if out.Len() > 0 {
			pending = true
		}
	}
	return out.String()
}

func Sum(a, b int64) int64 {
	return a + b
}

func Clamp(value, low, high int64) int64 {
	if value < low {
		return low
	}
	if value > high {
		return high
	}
	return value
}
