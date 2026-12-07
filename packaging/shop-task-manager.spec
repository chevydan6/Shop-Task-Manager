Name:           shop-task-manager
Version:        1.0.0
Release:        4%{?dist}
Summary:        Offline shop task and shift checklist manager
License:        NOASSERTION
BuildArch:      x86_64
Source0:        %{name}-%{version}.tar.gz
%global debug_package %{nil}
%global __provides_exclude_from ^/opt/shop-task-manager/.*$

%description
An offline desktop application for managing recurring shop tasks, shift
checklists, sign-offs, and local reports.

%prep
%autosetup -n %{name}-%{version}

%build

%install
mkdir -p %{buildroot}/opt/shop-task-manager
cp -a ShopTaskManager/. %{buildroot}/opt/shop-task-manager/
install -Dpm 0644 packaging/shop-task-manager.desktop \
    %{buildroot}%{_datadir}/applications/shop-task-manager.desktop
install -Dpm 0644 packaging/icons/shop-task-manager.svg \
    %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/shop-task-manager.svg

%files
/opt/shop-task-manager/
%{_datadir}/applications/shop-task-manager.desktop
%{_datadir}/icons/hicolor/scalable/apps/shop-task-manager.svg

%changelog
* Mon Nov 30 2026 Shop Task Manager maintainers - 1.0.0-1
- Initial Fedora local-install package
