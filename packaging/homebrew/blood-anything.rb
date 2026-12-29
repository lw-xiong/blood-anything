class BloodAnything < Formula
  include Language::Python::Virtualenv

  desc "Move code into Blood, verified against the original"
  homepage "https://github.com/lw-xiong/blood-anything"
  url "https://github.com/lw-xiong/blood-anything/archive/refs/tags/v0.2.37.tar.gz"
  sha256 "d06426c32314d610c4b7c1ec858545f83b8ae24d6cd50623ba3f9b44f3ae27a4"
  license "MIT"

  depends_on "python@3.14"

  def install
    virtualenv_install_with_resources
  end

  test do
    system bin/"blood-anything", "--version"
  end
end
