import { Children, isValidElement, useId, useRef } from 'react';
import type { ReactNode, ReactElement } from 'react';
import * as Select from '@radix-ui/react-select';
import * as Dialog from '@radix-ui/react-dialog';
import { Check, ChevronDown, X } from 'lucide-react';

export function Dropdown({
  value,
  onValueChange,
  children,
  'aria-label': label,
  required,
  disabled,
}: {
  value: string;
  onValueChange: (value: string) => void;
  children: ReactNode;
  'aria-label'?: string;
  required?: boolean;
  disabled?: boolean;
}) {
  const id = useId();
  const options = Children.toArray(children).filter(isValidElement) as ReactElement<{
    value: string;
    children: ReactNode;
  }>[];
  const placeholder = options.find((o) => !o.props.value)?.props.children || 'Choose an option';
  return (
    <Select.Root
      value={value}
      onValueChange={onValueChange}
      required={required}
      disabled={disabled}
    >
      <Select.Trigger id={id} aria-label={label} className="select-trigger">
        <Select.Value placeholder={placeholder} />
        <Select.Icon>
          <ChevronDown size={15} />
        </Select.Icon>
      </Select.Trigger>
      <Select.Portal>
        <Select.Content
          className="select-content"
          position="popper"
          sideOffset={7}
          collisionPadding={14}
        >
          <Select.ScrollUpButton className="select-scroll">
            <ChevronDown size={14} style={{ transform: 'rotate(180deg)' }} />
          </Select.ScrollUpButton>
          <Select.Viewport className="select-viewport">
            {options
              .filter((o) => o.props.value)
              .map((o) => (
                <Select.Item key={o.props.value} value={o.props.value} className="select-item">
                  <Select.ItemText>{o.props.children}</Select.ItemText>
                  <Select.ItemIndicator>
                    <Check size={15} />
                  </Select.ItemIndicator>
                </Select.Item>
              ))}
          </Select.Viewport>
          <Select.ScrollDownButton className="select-scroll">
            <ChevronDown size={14} />
          </Select.ScrollDownButton>
        </Select.Content>
      </Select.Portal>
    </Select.Root>
  );
}

export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  sheet = false,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description: string;
  children: ReactNode;
  sheet?: boolean;
}) {
  const opener = useRef<HTMLElement | null>(null);
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(value) => {
        if (!value) onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content
          className={sheet ? 'dialog-content device-sheet' : 'dialog-content'}
          onOpenAutoFocus={() => {
            opener.current = document.activeElement as HTMLElement;
          }}
          onCloseAutoFocus={(e) => {
            e.preventDefault();
            if (opener.current?.isConnected) opener.current.focus();
            else document.querySelector<HTMLElement>('.sidebar nav .active')?.focus();
          }}
        >
          <div className="dialog-heading">
            <div>
              <Dialog.Title>{title}</Dialog.Title>
              <Dialog.Description>{description}</Dialog.Description>
            </div>
            <Dialog.Close className="icon-button" aria-label={`Close ${title}`}>
              <X size={20} />
            </Dialog.Close>
          </div>
          <div className="dialog-body">{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
