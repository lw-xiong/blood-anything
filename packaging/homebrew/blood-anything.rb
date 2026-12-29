class BloodAnything < Formula
  include Language::Python::Virtualenv

  desc "Move code into Blood, verified against the original"
  homepage "https://github.com/lw-xiong/blood-anything"
  url "https://github.com/lw-xiong/blood-anything/archive/refs/tags/v0.3.0.tar.gz"
  sha256 "1d8e7b17130bbdd9db8f1229043a9390a2c2852fe3ad8f03ada211767da41f5f"
  license "MIT"

  depends_on "python@3.14"

  def install
    virtualenv_install_with_resources
  end

  test do
    system bin/"blood-anything", "--version"
  end
end
